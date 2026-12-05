"""WebSocket endpoint for a conversation session.

Phase 0: echo only. Control messages are JSON objects with a `type` field;
audio travels as binary frames (see PLAN_V1.md, section 6).
"""

import json
import logging
import uuid
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.logging_config import session_id_var

router = APIRouter()
log = logging.getLogger(__name__)


@router.websocket("/ws/session")
async def session_ws(ws: WebSocket) -> None:
    await ws.accept()
    session_id = uuid.uuid4().hex
    session_id_var.set(session_id)
    log.info("ws connected")
    await ws.send_json({"type": "session.ready", "session_id": session_id})

    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if (text := message.get("text")) is not None:
                await ws.send_json(_handle_text(text))
            elif (data := message.get("bytes")) is not None:
                await ws.send_json({"type": "echo.binary", "size": len(data)})
    except WebSocketDisconnect:
        pass
    finally:
        log.info("ws disconnected")


def _handle_text(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return {"type": "error", "message": "invalid JSON"}
    if not isinstance(payload, dict) or not isinstance(payload.get("type"), str):
        return {"type": "error", "message": "message must be an object with a string 'type'"}
    return {"type": "echo", "payload": payload}
