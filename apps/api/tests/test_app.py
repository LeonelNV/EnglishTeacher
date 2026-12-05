from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ws_sends_ready_then_echoes_json() -> None:
    with client.websocket_connect("/ws/session") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "session.ready"
        assert len(ready["session_id"]) == 32

        ws.send_json({"type": "session.start", "topic": "travel"})
        assert ws.receive_json() == {
            "type": "echo",
            "payload": {"type": "session.start", "topic": "travel"},
        }


def test_ws_reports_binary_frame_size() -> None:
    with client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_bytes(b"\x00\x01" * 160)
        assert ws.receive_json() == {"type": "echo.binary", "size": 320}


def test_ws_rejects_invalid_messages() -> None:
    with client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_text("not json")
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"no_type": True})
        assert ws.receive_json()["type"] == "error"
        ws.send_json([1, 2, 3])
        assert ws.receive_json()["type"] == "error"
