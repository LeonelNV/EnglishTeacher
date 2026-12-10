from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session as DBSession
from sqlmodel import select
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from app.models import LLMCall, Session, TurnMetrics
from app.services.container import Container, build_container
from app.services.tutor import FALLBACK_REPLY
from tests.fakes import FakeProvider, make_settings


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def container(tmp_path: Path, provider: FakeProvider) -> Container:
    return build_container(make_settings(tmp_path), provider_factory=lambda *a, **k: provider)


@pytest.fixture
def client(container: Container) -> Iterator[TestClient]:
    with TestClient(create_app(container)) as c:
        yield c


def receive_until(ws: WebSocketTestSession, msg_type: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    while True:
        msg = ws.receive_json()
        messages.append(msg)
        if msg["type"] == msg_type:
            return messages


def test_health_and_budget(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/budget").json() == {
        "spent_usd": 0.0,
        "limit_usd": 5.0,
        "stop_at_usd": 4.5,
    }


def test_conversation_flow(
    client: TestClient, container: Container, provider: FakeProvider
) -> None:
    provider.replies = [
        "[happy] Hey, I'm Aria! [curious] How are you?",
        "[surprised] Oh wow! [curious] What happened?",
    ]
    with client.websocket_connect("/ws/session") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "session.ready"
        session_id = ready["session_id"]

        ws.send_json({"type": "session.start", "topic": "travel"})
        opening = receive_until(ws, "tutor.turn_end")
        sentence = {"type": "tutor.sentence", "turn_id": 0}
        assert opening == [
            {**sentence, "idx": 0, "text": "Hey, I'm Aria!", "emotion": "happy"},
            {**sentence, "idx": 1, "text": "How are you?", "emotion": "curious"},
            {"type": "tutor.turn_end", "turn_id": 0},
        ]

        ws.send_json({"type": "user.text", "text": "  I lost my passport  "})
        reply = receive_until(ws, "tutor.turn_end")
        assert reply[0] == {"type": "transcript.user", "turn_id": 1, "text": "I lost my passport"}
        assert [m["text"] for m in reply[1:-1]] == ["Oh wow!", "What happened?"]
        assert reply[-1] == {"type": "tutor.turn_end", "turn_id": 2}

        ws.send_json({"type": "session.end"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()  # server persists, then closes

    assert "travel" in provider.calls[0][0]["content"]
    turns = container.store.turns(session_id)
    assert [(t.idx, t.role, t.text) for t in turns] == [
        (0, "assistant", "Hey, I'm Aria! How are you?"),
        (1, "user", "I lost my passport"),
        (2, "assistant", "Oh wow! What happened?"),
    ]
    with DBSession(container.store._engine) as db:
        session = db.get(Session, session_id)
        assert session is not None and session.ended_at is not None and session.topic == "travel"
        metrics = db.exec(select(TurnMetrics)).all()
        assert len(metrics) == 2 and all(m.llm_first_token_ms is not None for m in metrics)
        calls = db.exec(select(LLMCall)).all()
        assert [(c.purpose, c.turn_idx, c.status) for c in calls] == [
            ("tutor", 0, "ok"),
            ("tutor", 2, "ok"),
        ]
        assert all(c.cost_usd > 0 for c in calls)


def test_protocol_errors(client: TestClient) -> None:
    with client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_json({"type": "user.text", "text": "hi"})
        assert ws.receive_json() == {"type": "error", "message": "send session.start first"}
        ws.send_text("not json")
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "nope"})
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "user.text", "text": "x" * 1001})
        assert ws.receive_json()["type"] == "error"
        ws.send_bytes(b"\x00" * 10)
        assert ws.receive_json() == {"type": "error", "message": "send session.start first"}


def test_provider_failure_reports_error_and_ends_turn(
    client: TestClient, provider: FakeProvider
) -> None:
    provider.fail_after = 0
    with client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start"})
        msgs = receive_until(ws, "tutor.turn_end")
        assert msgs[0]["type"] == "error"
        assert "provider exploded" in msgs[0]["message"]
        assert msgs[-1] == {"type": "tutor.turn_end", "turn_id": 0}


def test_budget_exhausted_reports_error(tmp_path: Path, provider: FakeProvider) -> None:
    settings = make_settings(tmp_path, llm_budget_usd=0.0, llm_budget_margin_usd=0.0)
    container = build_container(settings, provider_factory=lambda *a, **k: provider)
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start"})
        msgs = receive_until(ws, "tutor.turn_end")
        assert "budget reached" in msgs[0]["message"]
    assert provider.calls == []  # never reached the provider


def test_new_message_interrupts_a_reply_in_progress(
    client: TestClient, container: Container, provider: FakeProvider
) -> None:
    provider.delay = 0.02
    provider.replies = [
        "[happy] Hi!",
        "[explaining] One. [explaining] Two. [explaining] Three. [explaining] Four. [happy] Five.",
        "[surprised] Oh, okay!",
    ]
    with client.websocket_connect("/ws/session") as ws:
        session_id = ws.receive_json()["session_id"]
        ws.send_json({"type": "session.start"})
        receive_until(ws, "tutor.turn_end")
        ws.send_json({"type": "user.text", "text": "tell me a long story"})
        receive_until(ws, "tutor.sentence")  # the long reply has started
        ws.send_json({"type": "user.text", "text": "stop, sorry"})
        msgs = receive_until(ws, "transcript.user")
        assert msgs[-1]["text"] == "stop, sorry"
        assert {"type": "tutor.turn_end", "turn_id": 2} in msgs
        final = receive_until(ws, "tutor.turn_end")
        assert [m["text"] for m in final if m["type"] == "tutor.sentence"] == ["Oh, okay!"]

    turns = container.store.turns(session_id)
    interrupted = next(t for t in turns if t.idx == 2)
    assert interrupted.text.startswith("One.") and "Five." not in interrupted.text
    # The tutor's history (sent to the LLM) also has the cut reply, not the full one.
    last_prompt = provider.calls[-1]
    assert not any("Five." in m["content"] for m in last_prompt)


def test_empty_answer_falls_back_to_asking_again(
    client: TestClient, provider: FakeProvider
) -> None:
    provider.replies = ["", ""]
    with client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start"})
        msgs = receive_until(ws, "tutor.turn_end")
        # Aria says something instead of leaving the learner in silence.
        assert [m["type"] for m in msgs] == ["tutor.sentence", "tutor.turn_end"]
        assert msgs[0]["text"] == FALLBACK_REPLY.text


def test_warmup_loads_only_local_models(tmp_path: Path) -> None:
    local = FakeProvider(is_local=True)
    container = build_container(make_settings(tmp_path), provider_factory=lambda *a, **k: local)
    with TestClient(create_app(container)) as client:
        assert client.post("/api/warmup").json() == {"local_llm": True}
    assert local.calls  # startup and the endpoint both warmed it up
    assert local.opts[0] == {"max_tokens": 1}
    assert container.store.total_llm_cost() == 0.0


def test_warmup_skips_remote_models(client: TestClient, provider: FakeProvider) -> None:
    assert client.post("/api/warmup").json() == {"local_llm": False}
    assert provider.calls == []
