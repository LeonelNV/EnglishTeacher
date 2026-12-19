"""Roleplay mode (PLAN_V2.md, section 7): scenarios, goal tracking, the twist, the
wrap-up, the scripted opening line and the roleplay summary."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from app.emotions import Emotion
from app.main import create_app
from app.providers.llm import ChatMessage
from app.services.container import Container, build_container
from app.services.roleplay import TWIST_NOTE, WRAP_UP_NOTE, GoalTracker, Scene
from app.services.scenarios import SCENARIOS_DIR, load_scenarios, scenarios, unused_phrases
from app.services.sentence_parser import SentenceParser
from app.services.tutor import Persona, Tutor
from tests.fakes import FakeProvider, make_client, make_settings

REPLY = "[happy] Sure thing! [curious] Anything else?"


def restaurant() -> Scene:
    return Scene(scenarios()["restaurant"])


# --- scenarios ----------------------------------------------------------------


def test_the_eight_scenarios_load() -> None:
    found = load_scenarios()
    assert set(found) == {
        "restaurant",
        "cafe",
        "airport_checkin",
        "hotel",
        "pharmacy",
        "store_return",
        "job_interview_it",
        "new_coworker",
    }
    levels = [s.level for s in found.values()]
    assert levels == sorted(levels)  # easiest first on the start screen


@pytest.mark.parametrize("scenario_id", sorted(load_scenarios()))
def test_opening_lines_are_tagged_sentences(scenario_id: str) -> None:
    scenario = scenarios()[scenario_id]
    parser = SentenceParser()
    sentences = [*parser.feed(scenario.opening_line), *parser.flush()]
    assert sentences
    joined = " ".join(s.tagged for s in sentences)
    assert joined == scenario.opening_line  # every sentence had a valid tag
    assert all(isinstance(s.emotion, Emotion) for s in sentences)
    assert scenario.twists, "every scene has a twist for halfway through"


def test_a_scenario_id_must_match_its_file(tmp_path: Path) -> None:
    source = (SCENARIOS_DIR / "cafe.yaml").read_text("utf-8")
    (tmp_path / "coffee.yaml").write_text(source, encoding="utf-8")
    with pytest.raises(ValueError, match="must match the file name"):
        load_scenarios(tmp_path)


def test_unused_phrases_ignore_case_and_punctuation() -> None:
    scenario = scenarios()["restaurant"]
    said = "um can I get a LEMONADE please and... could i get the check please"
    unused = {p.en for p in unused_phrases(scenario, said)}
    assert "Can I get a lemonade, please?" not in unused
    assert "Could I get the check, please?" not in unused
    assert "What comes with the burger?" in unused


# --- scene progress -----------------------------------------------------------


def test_twist_comes_once_half_the_goals_are_met() -> None:
    scene = restaurant()
    assert scene.mark(["order_drink"]) == ["order_drink"]
    assert scene.take_note() is None
    assert scene.mark(["order_drink", "ask_ingredient", "made_up"]) == ["ask_ingredient"]
    note = scene.take_note()
    assert note is not None and note.startswith(TWIST_NOTE.split("{")[0])
    assert scene.twist_used
    assert scene.take_note() is None  # said once
    scene.mark(["order_main"])
    assert scene.take_note() is None  # the twist is not repeated


def test_wrap_up_once_every_goal_is_met() -> None:
    scene = restaurant()
    scene.mark(["order_drink", "ask_ingredient", "order_main", "ask_bill"])
    assert scene.complete
    assert scene.take_note() == WRAP_UP_NOTE  # all at once: no twist, straight to the end
    assert scene.update() == {
        "type": "goals.update",
        "met": ["order_drink", "ask_ingredient", "order_main", "ask_bill"],
        "complete": True,
    }


def test_a_restored_scene_keeps_its_progress() -> None:
    scenario = scenarios()["restaurant"]
    done = Scene(scenario, met=["ask_bill", "order_drink", "ask_bill", "gone"], twist_used=True)
    assert done.met == ["ask_bill", "order_drink"]
    assert [g.id for g in done.pending()] == ["ask_ingredient", "order_main"]
    complete = Scene(scenario, met=[g.id for g in scenario.goals])
    complete.mark(["order_drink"])
    assert complete.take_note() is None  # was already told to close before the cut


def test_roleplay_prompt_shows_the_role_and_each_goal_status() -> None:
    scene = restaurant()
    scene.mark(["order_drink"])
    tutor = Tutor(
        llm=None,  # type: ignore[arg-type]
        summarizer=None,  # type: ignore[arg-type]
        persona=Persona("Aria", "a friendly person"),
        history_turns=12,
        scene=scene,
    )
    prompt = tutor.system_prompt()
    assert "A friendly waitress at a casual diner in Chicago" in prompt
    assert "- [done] Order something to drink" in prompt
    assert "- [pending] Ask for the check" in prompt
    assert "{{" not in prompt and "relaxed conversation between friends" not in prompt


# --- goal tracker -------------------------------------------------------------


async def test_goal_tracker_keeps_only_pending_goal_ids() -> None:
    provider = FakeProvider(json_replies=[json.dumps({"met": ["order_main", "ask_bill", "x"]})])
    llm, _ = make_client(provider, purpose="goals")
    scenario = scenarios()["restaurant"]
    pending = [g for g in scenario.goals if g.id != "ask_bill"]
    met = await GoalTracker(llm, scenario, "Aria").check(
        "What can I get you?", "The chicken sandwich, please.", pending
    )
    assert met == ["order_main"]
    system, user = provider.calls[0]
    assert "- order_main: Order a main dish" in system["content"]
    assert "ask_bill" not in system["content"]
    assert 'Learner\'s answer: "The chicken sandwich, please."' in user["content"]


async def test_goal_tracker_skips_empty_answers() -> None:
    provider = FakeProvider()
    llm, _ = make_client(provider, purpose="goals")
    scenario = scenarios()["restaurant"]
    assert await GoalTracker(llm, scenario, "Aria").check("Hi", "  ", scenario.goals) == []
    assert provider.calls == []


# --- over the WebSocket -------------------------------------------------------


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider(default=REPLY)


@pytest.fixture
def client(tmp_path: Path, provider: FakeProvider) -> Iterator[TestClient]:
    container = build_container(make_settings(tmp_path), provider_factory=lambda *a, **k: provider)
    with TestClient(create_app(container)) as c:
        yield c


def container_of(client: TestClient) -> Container:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    return container


def until(ws: WebSocketTestSession, msg_type: str) -> list[dict[str, Any]]:
    """JSON messages up to and including the first `msg_type`."""
    messages: list[dict[str, Any]] = []
    while True:
        message = ws.receive()
        if message.get("text") is None:
            continue
        msg = json.loads(message["text"])
        messages.append(msg)
        if msg["type"] == msg_type:
            return messages


def tutor_calls(provider: FakeProvider) -> list[list[ChatMessage]]:
    return [c for c in provider.calls if c[0]["content"].startswith("You are Aria")]


def goals_json(*ids: str) -> str:
    return json.dumps({"met": list(ids)})


def start_roleplay(ws: WebSocketTestSession, scenario_id: str = "restaurant") -> list[Any]:
    ws.receive_json()  # session.ready
    ws.send_json({"type": "session.start", "mode": "roleplay", "scenario_id": scenario_id})
    return until(ws, "tutor.turn_end")


def answer(ws: WebSocketTestSession, text: str) -> list[dict[str, Any]]:
    """Sends a typed answer that meets some goal; returns the messages until both the
    goals update and the end of the reply arrived (they run in parallel)."""
    ws.send_json({"type": "user.text", "text": text})
    messages: list[dict[str, Any]] = []
    while not {"goals.update", "tutor.turn_end"} <= {m["type"] for m in messages}:
        message = ws.receive()
        if message.get("text") is not None:
            messages.append(json.loads(message["text"]))
    return messages


def test_ready_says_when_to_show_a_hint(client: TestClient) -> None:
    with client.websocket_connect("/ws/session") as ws:
        ready = ws.receive_json()
    assert ready["roleplay"] == {"hint_after_s": 8.0, "end_after_s": 4.0}


def test_roleplay_opens_with_the_scripted_line_without_the_model(
    client: TestClient, provider: FakeProvider
) -> None:
    with client.websocket_connect("/ws/session") as ws:
        messages = start_roleplay(ws)
    assert messages[0] == {"type": "goals.update", "met": [], "complete": False}
    sentences = [m["text"] for m in messages if m["type"] == "tutor.sentence"]
    assert sentences == ["Hi there, welcome in!", "Can I start you off with something to drink?"]
    assert provider.calls == []


def test_unknown_scenario_is_refused(client: TestClient) -> None:
    with client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start", "mode": "roleplay", "scenario_id": "moon_base"})
        error = ws.receive_json()
    assert error == {
        "type": "error",
        "message": "Unknown roleplay scenario.",
        "code": "unknown_scenario",
    }


def test_goals_twist_wrap_up_and_summary(client: TestClient, provider: FakeProvider) -> None:
    provider.json_replies = [
        goals_json("order_drink", "ask_ingredient"),
        goals_json(),
        goals_json("order_main", "ask_bill"),
        goals_json(),
    ]
    with client.websocket_connect("/ws/session") as ws:
        ready = ws.receive_json()
        ws.send_json({"type": "session.start", "mode": "roleplay", "scenario_id": "restaurant"})
        until(ws, "tutor.turn_end")

        first = answer(ws, "Can I get a lemonade, please? What's in the burger?")
        assert {
            "type": "goals.update",
            "met": ["order_drink", "ask_ingredient"],
            "complete": False,
        } in first
        assert "Halfway" not in json.dumps(tutor_calls(provider)[0])  # tracked in parallel

        ws.send_json({"type": "user.text", "text": "Okay."})
        until(ws, "tutor.turn_end")
        twist_call = tutor_calls(provider)[1]
        assert twist_call[-1]["content"].startswith("Okay.\n\n[Halfway through the scene")

        third = answer(ws, "I'll have the chicken sandwich. Could I get the check, please?")
        everything = ["order_drink", "ask_ingredient", "order_main", "ask_bill"]
        assert {"type": "goals.update", "met": everything, "complete": True} in third
        # Aria didn't know yet: that reply is not a goodbye.
        assert "closing" not in next(m for m in third if m["type"] == "tutor.turn_end")
        ws.send_json({"type": "user.text", "text": "Thanks!"})
        goodbye = until(ws, "tutor.turn_end")[-1]
        assert tutor_calls(provider)[3][-1]["content"] == f"Thanks!\n\n{WRAP_UP_NOTE}"
        assert goodbye["closing"] is True  # the app hangs up after it
        ws.send_json({"type": "user.text", "text": "Bye!"})
        assert until(ws, "tutor.turn_end")[-1]["closing"] is True  # still saying goodbye

        ws.send_json({"type": "session.end"})
        summary = until(ws, "session.summary")[-1]

    roleplay = summary["roleplay"]
    assert roleplay["scenario_id"] == "restaurant" and roleplay["complete"] is True
    assert [g["met"] for g in roleplay["goals"]] == [True, True, True, True]
    unused = {p["en"] for p in roleplay["phrases"]}
    assert "Can I get a lemonade, please?" not in unused
    assert "Could I get the check, please?" not in unused
    assert "Does it have any onion in it?" in unused

    row = container_of(client).store.get_session(ready["session_id"])
    assert row is not None
    assert (row.mode, row.scenario_id, row.twist_used) == ("roleplay", "restaurant", True)
    assert row.goals_met == "order_drink,ask_ingredient,order_main,ask_bill"
    purposes = {c.purpose for c in container_of(client).store.llm_calls_of([row.id])}
    assert purposes == {"tutor", "goals"}


def test_a_failed_goal_check_does_not_break_the_call(
    client: TestClient, provider: FakeProvider
) -> None:
    provider.json_replies = ["not json", "still not json"]
    with client.websocket_connect("/ws/session") as ws:
        start_roleplay(ws)
        ws.send_json({"type": "user.text", "text": "A lemonade, please."})
        until(ws, "tutor.turn_end")
        ws.send_json({"type": "session.end"})
        summary = until(ws, "session.summary")[-1]
    assert [g["met"] for g in summary["roleplay"]["goals"]] == [False] * 4


def test_a_resumed_roleplay_keeps_its_goals(client: TestClient, provider: FakeProvider) -> None:
    provider.json_replies = [goals_json("order_drink")]
    with client.websocket_connect("/ws/session") as ws:
        session_id = ws.receive_json()["session_id"]
        ws.send_json({"type": "session.start", "mode": "roleplay", "scenario_id": "restaurant"})
        until(ws, "tutor.turn_end")
        answer(ws, "A lemonade, please.")
        ws.send_json({"type": "session.pause"})

    with client.websocket_connect(f"/ws/session?resume={session_id}") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start"})  # mode and scene come from the session
        messages = until(ws, "tutor.turn_end")
    assert messages[0] == {"type": "goals.update", "met": ["order_drink"], "complete": False}
    resumed = tutor_calls(provider)[-1]
    assert "- [done] Order something to drink" in resumed[0]["content"]
    assert "Hi there, welcome in!" in json.dumps(resumed)  # the opening line is in the history


def test_free_mode_is_unchanged(client: TestClient, provider: FakeProvider) -> None:
    with client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start", "topic": "football"})
        messages = until(ws, "tutor.turn_end")
    assert all(m["type"] != "goals.update" for m in messages)
    system = tutor_calls(provider)[0][0]["content"]
    assert "relaxed conversation between friends" in system
    assert "Topic: The learner chose: football." in system


def test_scenarios_endpoint_lists_cards_with_goals_and_hints(client: TestClient) -> None:
    body = client.get("/api/scenarios").json()
    assert len(body) == 8
    first = body[0]
    assert set(first) == {"id", "title_es", "title_en", "level", "user_role_es", "goals"}
    assert set(first["goals"][0]) == {"id", "es", "en", "phrases"}
    assert "aria_role" not in first  # what Aria is told stays on the server
