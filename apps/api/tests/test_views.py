"""Profile and metrics views: pure functions and the /api/profile and /api/metrics routes."""

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session as DBSession

from app.main import create_app
from app.models import (
    DrillAttempt,
    ErrorRecord,
    FluencyRecord,
    LessonSession,
    LLMCall,
    Session,
    TurnMetrics,
)
from app.services.container import Container, build_container
from app.services.metrics import (
    latency_by_origin,
    latency_stats,
    lesson_progress,
    llm_usage,
    percentile,
)
from app.services.profile import RECENT_ERRORS
from tests.fakes import FakeProvider, make_settings


def test_percentile_interpolates_between_values() -> None:
    assert percentile([], 50) is None
    assert percentile([7.0], 95) == 7.0
    assert percentile([4.0, 1.0, 3.0, 2.0], 50) == 2.5
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 0) == 1.0
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 100) == 5.0
    assert percentile([0.0, 10.0], 95) == pytest.approx(9.5)
    with pytest.raises(ValueError):
        percentile([1.0], 101)


def test_latency_stats_skip_stages_a_turn_did_not_measure() -> None:
    rows = [
        TurnMetrics(turn_id=1, stt_ms=100, end_to_first_audio_ms=1000),
        TurnMetrics(turn_id=2, stt_ms=300, end_to_first_audio_ms=2000),
        TurnMetrics(turn_id=3, end_to_first_audio_ms=3000),  # typed turn: no STT
    ]
    stats = {s["name"]: s for s in latency_stats(rows)}
    assert stats["stt_ms"] == {"name": "stt_ms", "n": 2, "p50": 200.0, "p95": 290.0}
    assert stats["end_to_first_audio_ms"]["p50"] == 2000.0
    assert stats["client_end_to_audio_ms"] == {
        "name": "client_end_to_audio_ms",
        "n": 0,
        "p50": None,
        "p95": None,
    }


def test_latency_by_origin_groups_sessions_and_keeps_display_order() -> None:
    sessions = [
        Session(id="t1", origin="tailnet", rtt_ms=80),
        Session(id="p1", origin="pc", rtt_ms=2),
        Session(id="t2", origin="tailnet", rtt_ms=120),
        Session(id="old"),  # before v2: no origin
    ]
    by_session = {
        "t1": [TurnMetrics(turn_id=1, client_end_to_audio_ms=1800, end_to_first_audio_ms=1500)],
        "t2": [TurnMetrics(turn_id=2, client_end_to_audio_ms=2200, end_to_first_audio_ms=1600)],
        "p1": [TurnMetrics(turn_id=3, client_end_to_audio_ms=1500, end_to_first_audio_ms=1450)],
        "old": [TurnMetrics(turn_id=4, end_to_first_audio_ms=1400)],
    }
    rows = latency_by_origin(sessions, by_session)
    assert [r["origin"] for r in rows] == ["pc", "tailnet", "unknown"]
    tailnet = rows[1]
    assert tailnet["sessions"] == 2 and tailnet["turns"] == 2
    assert tailnet["client_p50"] == 2000.0 and tailnet["server_p50"] == 1550.0
    assert tailnet["rtt_p50"] == 100.0
    assert rows[2]["turns"] == 0 and rows[2]["client_p50"] is None


def call(
    purpose: str,
    total_ms: float,
    status: str = "ok",
    cost: float = 0.001,
    session_id: str | None = None,
) -> LLMCall:
    return LLMCall(
        session_id=session_id,
        purpose=purpose,
        provider="fake",
        model="m",
        total_ms=total_ms,
        first_token_ms=total_ms / 2 if purpose == "tutor" else None,
        cost_usd=cost,
        status=status,
    )


def test_llm_usage_groups_by_purpose_and_times_only_successful_calls() -> None:
    usage = llm_usage(
        [
            call("tutor", 800),
            call("tutor", 1200),
            call("tutor", 30_000, status="error", cost=0.0),
            call("analyzer", 1000),
        ]
    )
    assert [u["purpose"] for u in usage] == ["tutor", "analyzer"]  # most calls first
    tutor = usage[0]
    assert tutor["calls"] == 3 and tutor["errors"] == 1
    assert tutor["p50_total_ms"] == 1000.0  # the failed 30 s call is left out
    assert tutor["p50_first_token_ms"] == 500.0
    assert tutor["cost_usd"] == 0.002
    assert usage[1]["p50_first_token_ms"] is None


# --- routes -------------------------------------------------------------------


@pytest.fixture
def container(tmp_path: Path) -> Container:
    provider = FakeProvider()
    return build_container(make_settings(tmp_path), provider_factory=lambda *a, **k: provider)


@pytest.fixture
def client(container: Container) -> Iterator[TestClient]:
    with TestClient(create_app(container)) as c:
        yield c


def error(session_id: str, turn_id: int, skill: str, original: str) -> ErrorRecord:
    return ErrorRecord(
        session_id=session_id,
        turn_id=turn_id,
        area="grammar",
        skill=skill,
        original=original,
        correction=original + "!",
        explanation_es="Explicación.",
        severity=2,
    )


def answer(
    container: Container,
    session_id: str,
    idx: int,
    errors: Sequence[tuple[str, str]] = (),
    well_used: Sequence[tuple[str, str]] = (),
) -> int:
    """Stores one learner answer with its analysis: `errors` as (skill, original),
    `well_used` as (skill, area). Returns the turn id."""
    store = container.store
    turn_id = store.add_turn(session_id, idx, "user", "text")
    fluency = FluencyRecord(
        turn_id=turn_id,
        session_id=session_id,
        words=20,
        speaking_ms=10_000,
        fillers=1,
        long_pauses=1,
        avg_pause_ms=800,
    )
    store.save_analysis(
        user_id="local",
        session_id=session_id,
        turn_id=turn_id,
        errors=[error(session_id, turn_id, skill, original) for skill, original in errors],
        well_used=well_used,
        fluency=fluency,
        alpha=0.15,
    )
    return turn_id


def test_profile_is_empty_before_any_analysis(client: TestClient) -> None:
    body = client.get("/api/profile").json()
    assert body == {
        "skills": [],
        "weak": [],
        "strong": [],
        "min_observations": 3,
        "fluency": [],
        "answers_analyzed": 0,
        "review_boxes": 5,
    }


def test_profile_shows_scores_trends_recent_errors_and_fluency(
    client: TestClient, container: Container
) -> None:
    store = container.store
    store.create_session("s1", topic=None)
    for i in range(4):
        answer(container, "s1", i, errors=[("word_order", f"phrase {i % 2}")])
    answer(container, "s1", 4, well_used=[("word_choice", "vocabulary")])
    for i in range(3):
        answer(container, "s1", 5 + i, well_used=[("past_simple", "grammar")])

    body = client.get("/api/profile").json()
    skills = {s["skill"]: s for s in body["skills"]}
    order = [s["skill"] for s in body["skills"]]
    assert order == ["word_order", "past_simple", "word_choice"]  # by area, weakest first
    word_order = skills["word_order"]
    assert word_order["n_observations"] == 4
    assert len(word_order["trend"]) == 4
    assert word_order["trend"] == sorted(word_order["trend"], reverse=True)  # going down
    assert word_order["score"] == word_order["trend"][-1]
    # Newest first, each phrase once.
    assert [e["original"] for e in word_order["recent_errors"]] == ["phrase 1", "phrase 0"]
    assert len(word_order["recent_errors"]) <= RECENT_ERRORS
    assert body["weak"] == ["word_order"]  # 3+ observations and below 0.5
    assert body["strong"] == ["past_simple"]  # word_choice has only 1 observation
    assert body["answers_analyzed"] == 8
    assert body["fluency"] == [
        {
            "session_id": "s1",
            "started_at": body["fluency"][0]["started_at"],
            "mode": "free",
            "scene": None,
            "level": None,
            "answers": 8,
            "words": 160,
            "wpm": 120.0,
            "fillers_per_100_words": 5.0,
            "long_pauses": 8,
        }
    ]


def test_metrics_cover_the_last_n_calls(client: TestClient, container: Container) -> None:
    store = container.store
    start = datetime(2026, 12, 1, tzinfo=UTC)
    with DBSession(store._engine) as db:
        for i in range(3):
            db.add(Session(id=f"s{i}", started_at=start + timedelta(days=i), topic=f"t{i}"))
        db.add(Session(id="unmeasured", started_at=start + timedelta(days=9)))
        db.commit()
    for i in range(3):
        for idx, ms in enumerate((1000.0 * (i + 1), 2000.0 * (i + 1))):
            turn_id = store.add_turn(f"s{i}", idx, "assistant", "hi")
            store.add_turn_metrics(TurnMetrics(turn_id=turn_id, end_to_first_audio_ms=ms))
        store.add_llm_call(call("tutor", 500, session_id=f"s{i}"))

    body = client.get("/api/metrics", params={"sessions": 2}).json()
    assert body["sessions"] == 2 and body["turns"] == 4
    assert [s["session_id"] for s in body["per_session"]] == ["s2", "s1"]  # newest first
    assert body["per_session"][0] == {
        "session_id": "s2",
        "started_at": body["per_session"][0]["started_at"],
        "topic": "t2",
        "mode": "free",
        "scene": None,
        "level": None,
        "test": False,
        "origin": None,
        "rtt_ms": None,
        "turns": 2,
        "end_to_first_audio_p50": 4500.0,
        "client_end_to_audio_p50": None,
        "cost_usd": 0.001,
    }
    e2e = next(s for s in body["latency"] if s["name"] == "end_to_first_audio_ms")
    assert e2e["n"] == 4 and e2e["p50"] == 3500.0  # 2000, 3000, 4000, 6000
    assert body["llm"][0]["calls"] == 2
    assert body["voices"] == [] and body["voice_chars"] is None
    assert set(body["budget"]) == {"spent_usd", "limit_usd"}

    everything = client.get("/api/metrics", params={"sessions": 0}).json()
    assert everything["sessions"] == 3  # the call without measured turns is left out
    assert client.get("/api/metrics", params={"sessions": -1}).status_code == 422


def test_metrics_can_show_one_mode(client: TestClient, container: Container) -> None:
    store = container.store
    store.create_session("free1", None)
    store.create_session("rp1", None, mode="roleplay", scenario_id="restaurant", level="C1")
    store.create_session("rp2", None, mode="roleplay", scenario_id="gone_scene")
    for sid in ("free1", "rp1", "rp2"):
        turn_id = store.add_turn(sid, 0, "assistant", "hi")
        store.add_turn_metrics(TurnMetrics(turn_id=turn_id, end_to_first_audio_ms=1000))

    roleplay = client.get("/api/metrics", params={"mode": "roleplay"}).json()
    assert {s["session_id"]: (s["scene"], s["level"]) for s in roleplay["per_session"]} == {
        "rp1": ("Ordering at a restaurant", "C1"),
        # Removed from app/scenarios/: its id. From before levels existed: B1.
        "rp2": ("gone_scene", "B1"),
    }
    assert roleplay["turns"] == 2
    free = client.get("/api/metrics", params={"mode": "free"}).json()
    assert [s["session_id"] for s in free["per_session"]] == ["free1"]
    assert client.get("/api/metrics").json()["sessions"] == 3
    assert client.get("/api/metrics", params={"mode": "lesson"}).json()["sessions"] == 0
    assert client.get("/api/metrics", params={"mode": "other"}).status_code == 422


# --- lessons ---------------------------------------------------------------------

DAY = datetime(2026, 12, 1, tzinfo=UTC)


def lesson(
    n: int, day: int, *firsts: str, skill: str = "articles"
) -> tuple[LessonSession, list[DrillAttempt]]:
    """A lesson on `day` with the first-try result of each drill; the ones not right
    get a right second try, which must not count."""
    row = LessonSession(
        id=n, session_id=f"l{n}", target_skills=skill, created_at=DAY + timedelta(days=day)
    )
    attempts = []
    for i, first in enumerate(firsts, 1):
        for attempt_n, result in enumerate([first] if first == "correct" else [first, "correct"]):
            attempts.append(
                DrillAttempt(
                    lesson_id=n,
                    session_id=f"l{n}",
                    skill=skill,
                    drill_n=i,
                    drill_type="fix",
                    prompt="p",
                    expected="e",
                    answer="a",
                    result=result,
                    attempt_n=attempt_n + 1,
                )
            )
    return row, attempts


def spoken(turn_id: int, day: int, words: int, mode: str = "free") -> tuple[Session, FluencyRecord]:
    return (
        Session(id=f"c{turn_id}", mode=mode, started_at=DAY + timedelta(days=day)),
        FluencyRecord(turn_id=turn_id, session_id=f"c{turn_id}", words=words),
    )


def test_lesson_progress_compares_the_calls_around_the_first_lesson() -> None:
    lessons = [
        lesson(1, 5, "correct", "incorrect", "partially_correct", "correct"),
        lesson(2, 6, "correct", "correct", "correct", "incorrect"),
        lesson(3, 7),  # ended before any drill
    ]
    fluency = [
        spoken(1, 0, 200),
        spoken(2, 1, 200, "roleplay"),
        spoken(3, 5, 500, "lesson"),  # a lesson's own answers don't count
        spoken(4, 8, 500),
    ]
    errors = [
        error("c1", 1, "articles", "a"),
        error("c1", 1, "articles", "b"),
        error("c2", 2, "articles", "c"),
        error("c2", 2, "word_order", "d"),  # another skill
        error("c3", 3, "articles", "e"),
        error("c4", 4, "articles", "f"),
        error("c9", 9, "articles", "g"),  # typed: no words counted
    ]
    (row,) = lesson_progress(lessons, errors, fluency, min_words=300)
    assert row["skill"] == "articles"
    assert [(x["right"], x["drills"]) for x in row["lessons"]] == [(2, 4), (3, 4)]
    assert row["before"] == {"words": 400, "errors": 3, "per_100_words": 0.75}
    assert row["after"] == {"words": 500, "errors": 1, "per_100_words": 0.2}
    # Too few words on one side: no rate there.
    (row,) = lesson_progress(lessons, errors, fluency, min_words=450)
    assert row["before"]["per_100_words"] is None
    assert row["after"]["per_100_words"] == 0.2
    assert lesson_progress([lesson(3, 7)], errors, fluency, 300) == []


def test_lessons_and_reviews_reach_the_views(client: TestClient, container: Container) -> None:
    store = container.store
    store.create_session("call", topic=None)
    answer(container, "call", 0, errors=[("articles", "x"), ("word_order", "y")])
    for sid, is_test in (("real", False), ("bench", True)):
        store.create_session(sid, None, mode="lesson", is_test=is_test)
        row = store.create_lesson(LessonSession(session_id=sid, target_skills="articles"))
        _, attempts = lesson(row.id or 0, 0, "correct", "incorrect")
        for attempt in attempts:
            attempt.session_id = sid
            store.add_drill_attempt(attempt)
    due = datetime(2027, 1, 5, 12, tzinfo=UTC)
    store.set_skill_review("local", "articles", 2, due, "passed")

    lessons = client.get("/api/metrics", params={"mode": "free"}).json()["lessons"]
    assert lessons["min_words"] == 1000
    (row_view,) = lessons["skills"]
    assert [x["session_id"] for x in row_view["lessons"]] == ["real"]  # not the test one
    assert (row_view["lessons"][0]["right"], row_view["lessons"][0]["drills"]) == (1, 2)
    assert row_view["before"] == {"words": 20, "errors": 1, "per_100_words": None}

    body = client.get("/api/profile").json()
    reviews = {s["skill"]: s["review"] for s in body["skills"]}
    assert reviews["word_order"] is None
    assert reviews["articles"]["box"] == 2
    assert datetime.fromisoformat(reviews["articles"]["next_due"]) == due
    assert body["review_boxes"] == 5


# --- test sessions and cleaning the profile ------------------------------------


def scores(container: Container) -> dict[str, tuple[float, int]]:
    return {
        s.skill: (round(s.score, 6), s.n_observations)
        for s in container.store.skill_states("local")
    }


def test_test_sessions_never_change_scores_and_stay_out_of_the_profile(
    client: TestClient, container: Container
) -> None:
    store = container.store
    store.create_session("real", topic=None)
    answer(container, "real", 0, errors=[("word_order", "a car red")])
    before = scores(container)

    store.create_session("bench", topic="my week", is_test=True)
    for i in range(3):
        turn_id = store.add_turn("bench", i, "user", "text")
        store.save_analysis(
            user_id="local",
            session_id="bench",
            turn_id=turn_id,
            errors=[error("bench", turn_id, "word_order", "a meeting very long")],
            well_used=[("past_simple", "grammar")],
            fluency=FluencyRecord(turn_id=turn_id, session_id="bench", words=10),
            alpha=0.15,
            update_profile=False,
        )

    assert scores(container) == before  # neither the existing skill nor a new one moved
    body = client.get("/api/profile").json()
    assert [s["skill"] for s in body["skills"]] == ["word_order"]
    word_order = body["skills"][0]
    assert len(word_order["trend"]) == 1
    assert [e["original"] for e in word_order["recent_errors"]] == ["a car red"]
    assert [c["session_id"] for c in body["fluency"]] == ["real"]
    assert body["answers_analyzed"] == 1


def test_rebuild_replays_only_the_real_calls(container: Container) -> None:
    store = container.store
    store.create_session("real", topic=None)
    store.create_session("synthetic", topic=None)
    answer(container, "synthetic", 0, errors=[("word_order", "x")])
    answer(container, "real", 0, well_used=[("word_order", "grammar")])
    answer(container, "synthetic", 1, errors=[("word_order", "y")])
    assert scores(container)["word_order"][1] == 3

    assert store.set_test_sessions(["synthetic", "missing"]) == 1
    assert store.rebuild_profile("local", alpha=0.15) == 1
    # As if only the real call had happened: one correct use from 0.5.
    assert scores(container) == {"word_order": (0.575, 1)}
    assert [round(o.score_after, 3) for o in store.skill_observations("local")] == [0.575]


def test_session_start_can_mark_a_test_run(client: TestClient, container: Container) -> None:
    with client.websocket_connect("/ws/session") as ws:
        session_id = ws.receive_json()["session_id"]
        ws.send_json({"type": "session.start", "test": True})
        ws.receive_json()
    with DBSession(container.store._engine) as db:
        row = db.get(Session, session_id)
        assert row is not None and row.is_test


def test_cleanup_resolves_unique_prefixes_and_backs_up_sqlite(
    container: Container, tmp_path: Path
) -> None:
    from scripts.profile_cleanup import backup, resolve

    store = container.store
    for sid in ("abc123", "abd456", "xyz789"):
        store.create_session(sid, topic=None)
    assert resolve(store, ["abc", "x"]) == ["abc123", "xyz789"]
    with pytest.raises(ValueError, match="2 calls"):
        resolve(store, ["ab"])
    with pytest.raises(ValueError, match="no call"):
        resolve(store, ["zzz"])

    db_file = tmp_path / "copy.db"
    db_file.write_bytes(b"data")
    copy = backup(f"sqlite:///{db_file}")
    assert copy is not None and copy.name.startswith("copy.db.bak-")
    assert copy.read_bytes() == b"data"
    assert backup(f"sqlite:///{tmp_path / 'missing.db'}") is None
