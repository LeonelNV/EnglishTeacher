"""Background analysis of learner answers over the WebSocket (phase 4): literal
transcription, analyzer, profile updates, `analysis.result` and `session.summary`."""

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from app.main import create_app
from app.services.container import Container, build_container
from app.ws.analysis import VERBATIM_PROMPT
from tests.fakes import FakeProvider, FakeSTT, FakeTTS, make_settings
from tests.test_voice_session import AUDIO, receive, receive_until_turn_end, speak, start

ERRORS = {
    "errors": [
        {
            "area": "grammar",
            "skill": "missing_subject",
            "original": "Today are playing",
            "correction": "Today they are playing",
            "explanation_es": "En inglés el sujeto no se omite.",
            "severity": 2,
        }
    ],
    "well_used": ["present_continuous"],
}


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider(default="[happy] Nice! [curious] Who won?")


@pytest.fixture
def literal() -> FakeSTT:
    return FakeSTT()


@pytest.fixture
def container(tmp_path: Path, provider: FakeProvider, literal: FakeSTT) -> Container:
    return build_container(
        make_settings(tmp_path, analysis_enabled=True, turn_hold_s=0),
        provider_factory=lambda *a, **k: provider,
        # The delay lets the second fragment start before the first one is transcribed,
        # so both form one answer (as when the learner pauses mid-sentence).
        speech=lambda _settings: (
            FakeSTT(["Today I'm playing", "the Miami Heat."], delay=0.2),
            FakeTTS(),
        ),
        analysis_speech=lambda _settings: literal,
    )


@pytest.fixture
def client(container: Container) -> Iterator[TestClient]:
    with TestClient(create_app(container)) as c:
        yield c


def receive_until(ws: WebSocketTestSession, kind: str) -> dict[str, Any]:
    while True:
        event, payload = receive(ws)
        if event == "json" and payload["type"] == kind:
            return payload  # type: ignore[no-any-return]


def hang_up(ws: WebSocketTestSession) -> dict[str, Any]:
    ws.send_json({"type": "session.end"})
    return receive_until(ws, "session.summary")


def test_answer_in_two_fragments_is_analyzed_once_with_the_literal_transcript(
    client: TestClient, container: Container, provider: FakeProvider, literal: FakeSTT
) -> None:
    provider.json_replies = [json.dumps(ERRORS)]
    literal.texts = ["Today are playing", "the Miami Heat."]
    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        speak(ws)
        speak(ws)  # goes on while the first fragment is transcribed: one answer
        receive_until_turn_end(ws)
        result = receive_until(ws, "analysis.result")
        summary = hang_up(ws)

    assert result["turn_ids"] == [1, 2]
    assert result["ok"] is True
    assert result["transcript"] == "Today are playing the Miami Heat."
    assert [e["original"] for e in result["errors"]] == ["Today are playing"]
    assert result["well_used"] == ["present_continuous"]
    assert result["fluency"]["fragments"] == 2
    assert result["fluency"]["words"] == 6
    # The literal pass got the disfluent style prompt; the analyzer saw Aria's question.
    assert literal.contexts == [VERBATIM_PROMPT, VERBATIM_PROMPT]
    analyzer_prompt = next(c for c in provider.calls if c[0]["content"].startswith("You analyze"))
    assert 'Tutor said: "Nice! Who won?"' in analyzer_prompt[1]["content"]

    store = container.store
    [error] = store.session_errors(session_id)
    assert (error.skill, error.severity) == ("missing_subject", 2)
    scores = {s.skill: round(s.score, 3) for s in store.skill_states("local")}
    assert scores == {"missing_subject": 0.45, "present_continuous": 0.575}
    assert len(store.session_fluency(session_id)) == 1

    assert summary["focus_areas"][0]["skill"] == "missing_subject"
    assert summary["strengths"] == [{"skill": "present_continuous", "area": "grammar", "count": 1}]
    assert summary["errors_by_area"] == {"grammar": 1, "vocabulary": 0, "fluency": 0}
    assert summary["stats"]["answers"] == 1


def test_literal_transcription_waits_while_the_learner_speaks(
    tmp_path: Path, provider: FakeProvider, literal: FakeSTT
) -> None:
    provider.json_replies = [json.dumps({"errors": [], "well_used": []})] * 2
    container = build_container(
        make_settings(tmp_path, analysis_enabled=True, turn_hold_s=0),
        provider_factory=lambda *a, **k: provider,
        speech=lambda _settings: (FakeSTT(), FakeTTS(delay=0.2)),
        analysis_speech=lambda _settings: literal,
    )
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        start(ws)
        speak(ws)
        receive_until(ws, "transcript.user")
        ws.send_json({"type": "user.speech_start"})  # the next answer starts
        time.sleep(0.6)
        # The first answer's reply is over, but the learner is talking: the GPU is theirs.
        assert literal.contexts == []
        ws.send_bytes(AUDIO)
        ws.send_json({"type": "user.speech_end", "client_ts": 0})
        receive_until(ws, "analysis.result")
        assert literal.contexts[0] == VERBATIM_PROMPT  # then it ran


def test_a_reply_cut_before_it_was_heard_does_not_split_the_answer(
    tmp_path: Path, provider: FakeProvider, literal: FakeSTT
) -> None:
    provider.json_replies = [json.dumps({"errors": [], "well_used": []})]
    literal.texts = ["Well, last weekend I went to the", "beach with my friends."]
    container = build_container(
        make_settings(tmp_path, analysis_enabled=True, turn_hold_s=0),
        provider_factory=lambda *a, **k: provider,
        # The first fragment sounds finished to the server ("...went to they."): it replies.
        speech=lambda _settings: (
            FakeSTT(["Well, last weekend I went to they.", "Beach with my friends."]),
            FakeTTS(delay=0.3),
        ),
        analysis_speech=lambda _settings: literal,
    )
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        start(ws)
        speak(ws)
        receive_until(ws, "transcript.user")
        speak(ws)  # goes on before any of the reply is heard
        result = receive_until(ws, "analysis.result")
        summary = hang_up(ws)

    assert result["turn_ids"] == [1, 3]
    assert result["transcript"] == "Well, last weekend I went to the beach with my friends."
    assert result["fluency"]["fragments"] == 2
    analyzer_prompt = next(c for c in provider.calls if c[0]["content"].startswith("You analyze"))
    assert 'Tutor said: "Nice! Who won?"' in analyzer_prompt[1]["content"]
    assert summary["stats"]["answers"] == 1


def test_the_last_answer_is_analyzed_on_hang_up(client: TestClient, provider: FakeProvider) -> None:
    provider.json_replies = [json.dumps(ERRORS)]
    with client.websocket_connect("/ws/session") as ws:
        start(ws)
        ws.send_json({"type": "user.text", "text": "Today are playing the Heat."})
        receive_until(ws, "transcript.user")
        summary = hang_up(ws)  # Aria's reply is cancelled; the answer is still analyzed
    assert summary["stats"]["answers"] == 1
    assert summary["errors_by_area"]["grammar"] == 1


def test_typed_answers_have_no_fluency(client: TestClient, provider: FakeProvider) -> None:
    provider.json_replies = [json.dumps({"errors": [], "well_used": []})]
    with client.websocket_connect("/ws/session") as ws:
        start(ws)
        ws.send_json({"type": "user.text", "text": "I went to the beach."})
        receive_until_turn_end(ws)
        result = receive_until(ws, "analysis.result")
    assert result["fluency"] is None
    assert (result["ok"], result["errors"]) == (True, [])


def test_analyzer_failure_does_not_touch_the_conversation(
    client: TestClient, container: Container, provider: FakeProvider
) -> None:
    provider.json_replies = ["not json", "still not json"]
    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        speak(ws, AUDIO)
        events = receive_until_turn_end(ws)
        result = receive_until(ws, "analysis.result")
    assert any(k == "json" and e["type"] == "tutor.sentence" for k, e in events)
    assert (result["ok"], result["errors"]) == (False, [])
    # Fluency is still measured and stored.
    assert result["fluency"] is not None
    assert len(container.store.session_fluency(session_id)) == 1


def test_profile_reaches_the_tutor_in_the_next_call(
    client: TestClient, container: Container, provider: FakeProvider
) -> None:
    from app.models import ErrorRecord

    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        hang_up(ws)
    turn_id = container.store.add_turn(session_id, 1, "user", "x")
    for _ in range(3):
        container.store.save_analysis(
            user_id="local",
            session_id=session_id,
            turn_id=turn_id,
            errors=[
                ErrorRecord(
                    session_id=session_id,
                    turn_id=turn_id,
                    area="grammar",
                    skill="articles",
                    original="a",
                    correction="the",
                    explanation_es=".",
                    severity=2,
                )
            ],
            well_used=[],
            fluency=None,
            alpha=0.15,
        )
    # Counted on the session, so a resumed call's summary includes earlier answers.
    assert container.store.get_session(session_id).answers == 3  # type: ignore[union-attr]
    with client.websocket_connect("/ws/session") as ws:
        start(ws)
    system_prompt = provider.calls[-1][0]["content"]
    assert "Weak skills, practice these: articles (grammar)." in system_prompt


def test_analysis_disabled_sends_no_summary(tmp_path: Path, provider: FakeProvider) -> None:
    container = build_container(
        make_settings(tmp_path),
        provider_factory=lambda *a, **k: provider,
        speech=lambda _settings: (FakeSTT(), FakeTTS()),
    )
    assert container.analyzer_llm is None
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        start(ws)
        speak(ws)
        receive_until_turn_end(ws)
        ws.send_json({"type": "session.end"})
        # The server closes the socket right away: no analysis.result, no summary.
        assert ws.receive()["type"] == "websocket.close"


def test_a_resumed_call_keeps_analyzing_into_the_same_session(
    client: TestClient, container: Container, provider: FakeProvider
) -> None:
    provider.json_replies = [json.dumps(ERRORS), json.dumps(ERRORS)]
    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        ws.send_json({"type": "user.text", "text": "Today are playing"})
        receive_until(ws, "analysis.result")
        ws.send_json({"type": "session.pause"})
    with client.websocket_connect(f"/ws/session?resume={session_id}") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start"})
        receive_until_turn_end(ws)
        ws.send_json({"type": "user.text", "text": "Today are playing again"})
        receive_until(ws, "analysis.result")
        summary = hang_up(ws)
    # Both answers, before and after the cut, belong to the call and its summary.
    assert len(container.store.session_errors(session_id)) == 2
    assert summary["stats"]["answers"] == 2


def test_an_error_sends_its_reviewed_skill_back_to_box_one(
    client: TestClient, container: Container, provider: FakeProvider, literal: FakeSTT
) -> None:
    store = container.store
    later = datetime.now(UTC) + timedelta(days=14)
    store.set_skill_review("local", "missing_subject", 4, later, "passed")
    store.set_skill_review("local", "articles", 3, later, "passed")
    provider.json_replies = [json.dumps(ERRORS)]
    literal.texts = ["Today are playing", "the Miami Heat."]
    with client.websocket_connect("/ws/session") as ws:
        start(ws)
        speak(ws)
        speak(ws)
        receive_until_turn_end(ws)
        receive_until(ws, "analysis.result")
        hang_up(ws)
    reviews = {r.skill: (r.box, r.last_result) for r in store.skill_reviews("local")}
    assert reviews == {"missing_subject": (1, "call_error"), "articles": (3, "passed")}
