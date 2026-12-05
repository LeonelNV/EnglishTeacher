"""WebSocket endpoint for a conversation session (PLAN_V1.md, section 6).

Phase 1: the learner types (`user.text`) and the tutor streams its reply as
`tutor.sentence` messages followed by `tutor.turn_end`. A new message while the
tutor is still replying cancels that reply, the same way barge-in will in phase 2.
"""

import asyncio
import contextlib
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.logging_config import session_id_var, turn_id_var
from app.models import TurnMetrics
from app.providers.llm import LLMError
from app.services.container import Container
from app.services.llm_client import CallContext
from app.services.tutor import Tutor
from app.ws.protocol import SessionEnd, SessionStart, UserText, client_message_adapter

router = APIRouter()
log = logging.getLogger(__name__)


@router.websocket("/ws/session")
async def session_ws(ws: WebSocket) -> None:
    await ws.accept()
    container: Container = ws.app.state.container
    await ConversationSession(ws, container).run()


class ConversationSession:
    def __init__(self, ws: WebSocket, container: Container) -> None:
        self._ws = ws
        self._c = container
        self._send_lock = asyncio.Lock()
        self.session_id = uuid.uuid4().hex
        self._tutor: Tutor | None = None
        self._next_turn = 0
        self._reply_task: asyncio.Task[None] | None = None
        self._generating = False
        self._closed = False

    async def run(self) -> None:
        session_id_var.set(self.session_id)
        log.info("ws connected")
        await self._send({"type": "session.ready", "session_id": self.session_id})
        try:
            while True:
                message = await self._ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if (text := message.get("text")) is not None:
                    if not await self._handle_text(text):
                        break
                elif message.get("bytes") is not None:
                    await self._error("audio is not supported yet")
        except WebSocketDisconnect:
            pass
        finally:
            await self._shutdown()
            log.info("ws disconnected")

    # --- incoming ---------------------------------------------------------

    async def _handle_text(self, raw: str) -> bool:
        """Returns False when the session should close."""
        try:
            msg = client_message_adapter.validate_json(raw)
        except ValidationError as exc:
            await self._error(f"invalid message: {exc.errors()[0]['msg']}")
            return True

        if isinstance(msg, SessionStart):
            await self._start(msg.topic)
        elif isinstance(msg, UserText):
            await self._user_text(msg.text)
        elif isinstance(msg, SessionEnd):
            await self._shutdown()  # persist before closing, so the client sees a final state
            await self._ws.close()
            return False
        else:
            await self._error(f"'{msg.type}' is not supported yet")
        return True

    async def _start(self, topic: str | None) -> None:
        if self._tutor is not None:
            await self._error("session already started")
            return
        await asyncio.to_thread(self._c.store.create_session, self.session_id, topic)
        s = self._c.settings
        self._tutor = Tutor(
            llm=self._c.tutor_llm,
            summarizer=self._c.background_llm,
            persona=self._c.persona,
            history_turns=s.history_turns,
            topic=topic,
            session_id=self.session_id,
        )
        log.info("session started", extra={"topic": topic})
        self._start_reply(None)

    async def _user_text(self, text: str) -> None:
        if self._tutor is None:
            await self._error("send session.start first")
            return
        text = text.strip()
        if not text:
            await self._error("empty message")
            return
        await self._cancel_reply()
        idx = self._take_turn_idx()
        await asyncio.to_thread(self._c.store.add_turn, self.session_id, idx, "user", text)
        await self._send({"type": "transcript.user", "turn_id": idx, "text": text})
        self._start_reply(text)

    # --- tutor reply --------------------------------------------------------

    def _start_reply(self, user_text: str | None) -> None:
        self._generating = True
        self._reply_task = asyncio.create_task(self._reply(user_text, self._take_turn_idx()))

    async def _reply(self, user_text: str | None, idx: int) -> None:
        assert self._tutor is not None
        turn_id_var.set(idx)
        ctx = CallContext(session_id=self.session_id, turn_idx=idx)
        start = time.perf_counter()
        first_sentence_ms: float | None = None
        sentences: list[str] = []
        try:
            async for sentence in self._tutor.respond(user_text, ctx):
                if first_sentence_ms is None:
                    first_sentence_ms = (time.perf_counter() - start) * 1000
                sentences.append(sentence.text)
                await self._send(
                    {
                        "type": "tutor.sentence",
                        "turn_id": idx,
                        "idx": sentence.idx,
                        "text": sentence.text,
                        "emotion": sentence.emotion.value,
                    }
                )
            if not sentences:
                await self._error("The tutor gave an empty answer. Please try again.")
        except LLMError as exc:
            log.error("tutor reply failed", extra={"error": str(exc)})
            await self._error(f"The tutor could not answer: {exc}")
        except Exception:
            log.exception("tutor reply crashed")
            await self._error("Internal error while answering.")
        finally:
            # From here on the reply is final: a new user message waits instead of cancelling.
            self._generating = False
            if sentences:
                await asyncio.to_thread(
                    self._save_assistant_turn, idx, " ".join(sentences), ctx, first_sentence_ms
                )
            with contextlib.suppress(Exception):
                await self._send({"type": "tutor.turn_end", "turn_id": idx})

    def _save_assistant_turn(
        self, idx: int, text: str, ctx: CallContext, first_sentence_ms: float | None
    ) -> None:
        turn_id = self._c.store.add_turn(self.session_id, idx, "assistant", text)
        self._c.store.add_turn_metrics(
            TurnMetrics(
                turn_id=turn_id,
                llm_first_token_ms=ctx.record.first_token_ms if ctx.record else None,
                llm_first_sentence_ms=first_sentence_ms,
            )
        )

    async def _cancel_reply(self) -> None:
        """Interrupts a reply that is still being generated, or waits for one being saved."""
        task = self._reply_task
        if task is None or task.done():
            return
        if self._generating:
            task.cancel()
            log.info("reply interrupted")
        await asyncio.gather(task, return_exceptions=True)

    def _take_turn_idx(self) -> int:
        idx = self._next_turn
        self._next_turn += 1
        return idx

    # --- outgoing / lifecycle -------------------------------------------------

    async def _send(self, payload: dict[str, Any]) -> None:
        async with self._send_lock:
            await self._ws.send_json(payload)

    async def _error(self, message: str) -> None:
        with contextlib.suppress(Exception):
            await self._send({"type": "error", "message": message})

    async def _shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self._cancel_reply()
        if self._tutor is not None:
            await self._tutor.close()
            await asyncio.to_thread(self._c.store.end_session, self.session_id)
