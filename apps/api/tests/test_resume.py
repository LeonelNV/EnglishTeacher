"""Continuing a call over a new socket (PLAN_V2.md, section 4.3): pause, resume,
takeover of a half-dead socket, and the network round trip by origin."""

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from app.services.container import Container, build_container
from app.services.tutor import CALL_RESUMED
from tests.fakes import FakeProvider, make_settings


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider(default="[happy] Hey! [curious] How are you?")


def make_client(tmp_path: Path, provider: FakeProvider, **settings: Any) -> TestClient:
    container = build_container(
        make_settings(tmp_path, **settings), provider_factory=lambda *a, **k: provider
    )
    return TestClient(create_app(container))


@pytest.fixture
def client(tmp_path: Path, provider: FakeProvider) -> Iterator[TestClient]:
    with make_client(tmp_path, provider) as c:
        yield c


def container_of(client: TestClient) -> Container:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    return container


def json_until(ws: WebSocketTestSession, msg_type: str) -> list[dict[str, Any]]:
    """JSON messages up to and including the first `msg_type` (audio frames skipped)."""
    messages: list[dict[str, Any]] = []
    while True:
        message = ws.receive()
        if message.get("text") is None:
            continue
        msg = json.loads(message["text"])
        messages.append(msg)
        if msg["type"] == msg_type:
            return messages


def wait_closed(ws: WebSocketTestSession) -> int:
    """Skips frames until the server closes the socket; returns the close code."""
    while True:
        message = ws.receive()
        if message["type"] == "websocket.close":
            code: int = message["code"]
            return code


def first_call(client: TestClient, **start: Any) -> str:
    """Opening, one learner answer and its reply; then the app is paused."""
    with client.websocket_connect("/ws/session") as ws:
        session_id: str = ws.receive_json()["session_id"]
        ws.send_json({"type": "session.start", **start})
        json_until(ws, "tutor.turn_end")
        ws.send_json({"type": "user.text", "text": "I went to Monterrey"})
        json_until(ws, "tutor.turn_end")
        ws.send_json({"type": "session.pause"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    return session_id


def test_paused_call_resumes_with_its_history(client: TestClient, provider: FakeProvider) -> None:
    session_id = first_call(client, topic="travel", origin="tailnet")
    store = container_of(client).store
    paused = store.get_session(session_id)
    assert paused is not None and paused.ended_at is not None and paused.origin == "tailnet"

    provider.replies = ["[happy] Welcome back! [curious] So, Monterrey?"]
    with client.websocket_connect(f"/ws/session?resume={session_id}") as ws:
        ready = ws.receive_json()
        assert ready["session_id"] == session_id and ready["resumed"] is True
        # The topic and test flag come from the stored session, not from this message.
        ws.send_json({"type": "session.start", "topic": "ignored"})
        reply = json_until(ws, "tutor.turn_end")
        assert reply[0]["turn_id"] == 3  # turn ids go on after the stored ones
        assert store.get_session(session_id).ended_at is None  # type: ignore[union-attr]
        ws.send_json({"type": "session.end"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    sent = provider.calls[-1]
    assert "travel" in sent[0]["content"] and "ignored" not in sent[0]["content"]
    assert sent[-1] == {"role": "user", "content": CALL_RESUMED}
    assert any(m["content"] == "I went to Monterrey" for m in sent)
    turns = store.turns(session_id)
    assert [(t.idx, t.role) for t in turns] == [
        (0, "assistant"),
        (1, "user"),
        (2, "assistant"),
        (3, "assistant"),
    ]
    assert store.get_session(session_id).ended_at is not None  # type: ignore[union-attr]


def test_pause_mid_reply_drops_it_and_the_resumed_call_answers_the_learner(
    tmp_path: Path,
) -> None:
    provider = FakeProvider(default="[happy] Hey! [curious] How are you?")
    with make_client(tmp_path, provider) as client:
        with client.websocket_connect("/ws/session") as ws:
            session_id = ws.receive_json()["session_id"]
            ws.send_json({"type": "session.start"})
            json_until(ws, "tutor.turn_end")
            provider.delay = 0.05  # the next reply streams slowly
            ws.send_json({"type": "user.text", "text": "My dog is called Rocky"})
            json_until(ws, "transcript.user")
            # Locked before any of the reply was heard.
            ws.send_json({"type": "session.pause", "turn_id": 2})
            wait_closed(ws)
        provider.delay = 0
        store = container_of(client).store
        # Cut before any sentence: the reply was never stored.
        last = store.turns(session_id)[-1]
        assert (last.role, last.text) == ("user", "My dog is called Rocky")

        with client.websocket_connect(f"/ws/session?resume={session_id}") as ws:
            ws.receive_json()
            ws.send_json({"type": "session.start"})
            json_until(ws, "tutor.turn_end")
    sent = provider.calls[-1]
    # No welcome-back note: Aria answers what the learner said before the cut.
    assert sent[-1] == {"role": "user", "content": "My dog is called Rocky"}


def test_resume_of_an_unknown_or_old_call_fails(tmp_path: Path, provider: FakeProvider) -> None:
    with make_client(tmp_path, provider, resume_window_s=0.05) as client:
        with client.websocket_connect("/ws/session?resume=nope") as ws:
            error = ws.receive_json()
            assert error["type"] == "error" and error["code"] == "resume_failed"
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()

        session_id = first_call(client)
        time.sleep(0.1)
        with client.websocket_connect(f"/ws/session?resume={session_id}") as ws:
            assert ws.receive_json()["code"] == "resume_failed"


def test_resumed_socket_takes_over_a_half_dead_one(client: TestClient) -> None:
    with client.websocket_connect("/ws/session") as old:
        session_id = old.receive_json()["session_id"]
        old.send_json({"type": "session.start"})
        json_until(old, "tutor.turn_end")
        # The phone came back on another network; the old socket never closed.
        with client.websocket_connect(f"/ws/session?resume={session_id}") as new:
            assert new.receive_json()["resumed"] is True
            assert wait_closed(old) == 4000
            new.send_json({"type": "session.start"})
            assert json_until(new, "tutor.turn_end")[-1]["turn_id"] == 1


def test_resume_without_reply_lets_a_paused_call_hang_up(
    client: TestClient, provider: FakeProvider
) -> None:
    session_id = first_call(client)
    calls = len(provider.calls)
    with client.websocket_connect(f"/ws/session?resume={session_id}") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start", "reply": False})
        ws.send_json({"type": "session.end"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert len(provider.calls) == calls  # Aria said nothing


def test_pings_measure_the_round_trip(tmp_path: Path, provider: FakeProvider) -> None:
    with make_client(tmp_path, provider, ping_interval_s=0.02) as client:
        with client.websocket_connect("/ws/session") as ws:
            session_id = ws.receive_json()["session_id"]
            ws.send_json({"type": "session.start", "origin": "pc"})
            pongs = 0
            while pongs < 3:
                msg = json_until(ws, "ping")[-1]
                ws.send_json({"type": "pong", "id": msg["id"]})
                pongs += 1
            ws.send_json({"type": "pong", "id": 999})  # unknown: ignored
            ws.send_json({"type": "session.end"})
            wait_closed(ws)
        row = container_of(client).store.get_session(session_id)
    assert row is not None and row.origin == "pc"
    assert row.rtt_ms is not None and row.rtt_ms >= 0
