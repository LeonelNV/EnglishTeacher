"""WebSocket endpoint for a conversation session (PLAN_V1.md, section 6).

A learner turn arrives as audio (binary frames, then `user.speech_end`) or as
`user.text`. Audio goes through STT; the tutor streams its reply sentence by
sentence (`tutor.sentence`), and each sentence is synthesized and sent as a binary
audio frame while the next one is still being generated.

Barge-in: `user.speech_start` cancels the reply in progress (LLM and TTS). The
client says which sentences it had already played; the rest is dropped from the
history and the stored turn.
"""

import asyncio
import contextlib
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.audio import MAX_TURN_BYTES, STT_SAMPLE_RATE, TTS_SAMPLE_RATE, pack_audio_frame
from app.logging_config import session_id_var, turn_id_var
from app.models import TurnMetrics
from app.providers.llm import LLMError
from app.services.audio_log import AudioLog
from app.services.container import Container
from app.services.llm_client import CallContext
from app.services.sentence_parser import Sentence
from app.services.turn_taking import looks_unfinished
from app.services.tutor import Tutor
from app.ws.protocol import (
    ClientMetrics,
    SessionEnd,
    SessionStart,
    UserSpeechEnd,
    UserSpeechStart,
    UserText,
    client_message_adapter,
)

router = APIRouter()
log = logging.getLogger(__name__)

_MAX_STT_CONTEXT_CHARS = 600


@router.websocket("/ws/session")
async def session_ws(ws: WebSocket) -> None:
    await ws.accept()
    container: Container = ws.app.state.container
    await ConversationSession(ws, container).run()


def _ms_since(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


@dataclass
class TurnTiming:
    """Latencies of one learner turn → tutor reply, all relative to `received_at`."""

    received_at: float = field(default_factory=time.perf_counter)
    stt_ms: float | None = None
    llm_first_sentence_ms: float | None = None
    tts_first_audio_ms: float | None = None
    end_to_first_audio_ms: float | None = None
    hold_ms: float | None = None


@dataclass
class Reply:
    idx: int
    sentences: list[Sentence] = field(default_factory=list)  # sent to the client
    db_turn_id: int | None = None
    heard: int | None = None  # set by barge-in: how many sentences the learner heard
    client_latency_ms: float | None = None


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
        self._replies: dict[int, Reply] = {}
        self._current_reply: Reply | None = None
        # Learner audio of the turn being received.
        self._audio = bytearray()
        self._audio_overflow = False
        # STT jobs run one after another, so turns keep their order.
        self._stt_task: asyncio.Task[None] | None = None
        # Bumped on every speech start: a transcription only triggers a reply if the
        # learner has not started talking again meanwhile (they may just have paused).
        self._speech_seq = 0
        self._deferred_user_turn = False  # learner text stored but not answered yet
        # Waiting to see if the learner finishes a turn that sounded unfinished.
        self._hold_task: asyncio.Task[None] | None = None
        # Learner text since the last reply started: STT context for the next fragment.
        self._learner_since_reply: list[str] = []
        s = container.settings
        self._audio_log = AudioLog(Path(s.audio_dir), self.session_id) if s.save_audio else None

    async def run(self) -> None:
        session_id_var.set(self.session_id)
        log.info("ws connected")
        await self._send(
            {
                "type": "session.ready",
                "session_id": self.session_id,
                "audio": {
                    "input": self._c.stt is not None,
                    "output": self._c.tts is not None,
                    "input_sample_rate": STT_SAMPLE_RATE,
                    "output_sample_rate": TTS_SAMPLE_RATE,
                },
            }
        )
        try:
            while True:
                message = await self._ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if (text := message.get("text")) is not None:
                    if not await self._handle_text(text):
                        break
                elif (data := message.get("bytes")) is not None:
                    await self._handle_audio(data)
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
        elif isinstance(msg, UserSpeechStart):
            await self._speech_start(msg)
        elif isinstance(msg, UserSpeechEnd):
            await self._speech_end()
        elif isinstance(msg, ClientMetrics):
            await self._client_metrics(msg)
        elif isinstance(msg, SessionEnd):
            await self._shutdown()  # persist before closing, so the client sees a final state
            await self._ws.close()
            return False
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
            first_token_timeout=s.tutor_first_token_timeout_s,
        )
        log.info("session started", extra={"topic": topic})
        self._start_reply(TurnTiming())

    async def _user_text(self, text: str) -> None:
        if self._tutor is None:
            await self._error("send session.start first")
            return
        text = text.strip()
        if not text:
            await self._error("empty message")
            return
        timing = TurnTiming()
        self._speech_seq += 1  # a pending transcription must not answer on top of this
        self._cancel_hold()
        await self._cancel_reply()
        await self._add_user_turn(text)
        self._deferred_user_turn = False
        self._start_reply(timing)

    async def _handle_audio(self, data: bytes) -> None:
        if self._tutor is None:
            await self._error("send session.start first")
            return
        if len(self._audio) + len(data) > MAX_TURN_BYTES:
            if not self._audio_overflow:
                await self._error("That turn was too long. Please try shorter turns.")
            self._audio_overflow = True
            return
        self._audio.extend(data)

    async def _speech_start(self, msg: UserSpeechStart) -> None:
        self._speech_seq += 1
        self._cancel_hold()  # they went on: answer after this part instead
        self._audio.clear()
        self._audio_overflow = False
        if msg.turn_id is not None:
            reply = self._replies.get(msg.turn_id)
        elif self._generating:
            # The client had not received any sentence of the reply yet: none was heard.
            reply = self._current_reply
        else:
            reply = None
        if reply is not None:
            reply.heard = 0 if msg.played_idx is None else msg.played_idx + 1
        await self._cancel_reply()
        if reply is not None:
            await self._apply_barge_in(reply)

    async def _speech_end(self) -> None:
        if self._tutor is None:
            await self._error("send session.start first")
            return
        pcm, overflow = bytes(self._audio), self._audio_overflow
        self._audio.clear()
        self._audio_overflow = False
        if overflow:
            return
        if not pcm:
            await self._error("no audio received for this turn")
            return
        if self._c.stt is None:
            await self._error("Voice input is disabled on the server (STT_PROVIDER=none).")
            return
        timing = TurnTiming()
        previous = self._stt_task
        self._stt_task = asyncio.create_task(
            self._voice_turn(pcm, timing, self._speech_seq, previous)
        )

    async def _voice_turn(
        self, pcm: bytes, timing: TurnTiming, seq: int, previous: asyncio.Task[None] | None
    ) -> None:
        assert self._c.stt is not None
        if previous is not None:
            await asyncio.gather(previous, return_exceptions=True)
        context = self._stt_context()  # saved with the audio even when not used
        use_context = self._c.settings.whisper_context
        start = time.perf_counter()
        try:
            transcript = await self._c.stt.transcribe(pcm, context if use_context else "")
        except Exception:
            log.exception("stt failed")
            await self._error("Sorry, I could not process that audio.")
            return
        timing.stt_ms = _ms_since(start)
        text = transcript.text.strip()
        log.info(
            "stt done",
            extra={"ms": timing.stt_ms, "audio_ms": round(transcript.audio_ms), "chars": len(text)},
        )
        if self._audio_log is not None:
            record = {
                "ts": datetime.now(UTC).isoformat(timespec="seconds"),
                "model": self._c.settings.whisper_model,
                "text": transcript.text,
                "context": context,
                "context_used": use_context,
                "stt_ms": timing.stt_ms,
                "words": [[w.text, round(w.probability, 3)] for w in transcript.words],
            }
            await self._save_audio(self._audio_log, pcm, record)
        if seq != self._speech_seq:
            # The learner is talking again: store this part and answer after the next one.
            if text:
                await self._add_user_turn(text)
                self._deferred_user_turn = True
                log.info("learner kept talking; reply deferred")
            return
        if not text and not self._deferred_user_turn:
            # Nothing intelligible: the client goes back to listening.
            await self._send({"type": "transcript.user", "turn_id": None, "text": ""})
            return
        await self._cancel_reply()
        if text:
            await self._add_user_turn(text)
            if self._c.settings.turn_hold_s > 0 and looks_unfinished(text):
                self._deferred_user_turn = True
                self._hold_task = asyncio.create_task(self._hold_then_reply(seq, timing))
                return
        self._deferred_user_turn = False
        self._start_reply(timing)

    async def _hold_then_reply(self, seq: int, timing: TurnTiming) -> None:
        """Answers an unfinished-sounding turn only if the learner stays silent."""
        start = time.perf_counter()
        wait = self._c.settings.turn_hold_s - (start - timing.received_at)
        if wait > 0:
            await asyncio.sleep(wait)
        if seq != self._speech_seq or self._closed:
            return
        timing.hold_ms = _ms_since(start)
        log.info("unfinished turn, learner stayed silent", extra={"hold_ms": timing.hold_ms})
        self._deferred_user_turn = False
        self._start_reply(timing)

    def _cancel_hold(self) -> None:
        if self._hold_task is not None and not self._hold_task.done():
            self._hold_task.cancel()
        self._hold_task = None

    def _stt_context(self) -> str:
        """What was said right before this learner turn: the part of Aria's last reply
        the learner heard, then their own earlier fragments of the same answer."""
        parts: list[str] = []
        if self._replies:
            last = self._replies[max(self._replies)]
            heard = last.sentences if last.heard is None else last.sentences[: last.heard]
            parts.extend(s.text for s in heard)
        parts.extend(self._learner_since_reply)
        context = " ".join(parts)
        if len(context) > _MAX_STT_CONTEXT_CHARS:  # Whisper keeps ~220 prompt tokens
            context = context[-_MAX_STT_CONTEXT_CHARS:].split(" ", 1)[-1]
        return context

    async def _save_audio(self, audio_log: AudioLog, pcm: bytes, record: dict[str, Any]) -> None:
        try:
            await asyncio.to_thread(audio_log.save, pcm, record)
        except OSError:
            log.exception("could not save the turn audio")

    async def _add_user_turn(self, text: str) -> None:
        assert self._tutor is not None
        idx = self._take_turn_idx()
        self._tutor.add_user_message(text)
        self._learner_since_reply.append(text)
        await asyncio.to_thread(self._c.store.add_turn, self.session_id, idx, "user", text)
        await self._send({"type": "transcript.user", "turn_id": idx, "text": text})

    async def _client_metrics(self, msg: ClientMetrics) -> None:
        reply = self._replies.get(msg.turn_id)
        if reply is None:
            return
        reply.client_latency_ms = msg.end_to_audio_ms
        if reply.db_turn_id is not None:
            await asyncio.to_thread(
                self._c.store.set_client_latency, reply.db_turn_id, msg.end_to_audio_ms
            )

    # --- tutor reply --------------------------------------------------------

    def _start_reply(self, timing: TurnTiming) -> None:
        self._generating = True
        self._learner_since_reply.clear()
        idx = self._take_turn_idx()
        self._reply_task = asyncio.create_task(self._reply(Reply(idx), timing))

    async def _reply(self, reply: Reply, timing: TurnTiming) -> None:
        assert self._tutor is not None
        idx = reply.idx
        self._replies[idx] = reply
        self._current_reply = reply
        turn_id_var.set(idx)
        ctx = CallContext(session_id=self.session_id, turn_idx=idx)
        llm_start = time.perf_counter()
        speech_queue: asyncio.Queue[Sentence | None] = asyncio.Queue()
        speaker = (
            asyncio.create_task(self._speak(idx, speech_queue, timing))
            if self._c.tts is not None
            else None
        )
        try:
            async for sentence in self._tutor.respond(None, ctx):
                if timing.llm_first_sentence_ms is None:
                    timing.llm_first_sentence_ms = _ms_since(llm_start)
                reply.sentences.append(sentence)
                await self._send(
                    {
                        "type": "tutor.sentence",
                        "turn_id": idx,
                        "idx": sentence.idx,
                        "text": sentence.text,
                        "emotion": sentence.emotion.value,
                    }
                )
                speech_queue.put_nowait(sentence)
            if not reply.sentences:
                await self._error("The tutor gave an empty answer. Please try again.")
            if speaker is not None:
                speech_queue.put_nowait(None)
                await speaker
        except LLMError as exc:
            log.error("tutor reply failed", extra={"error": str(exc)})
            await self._error(f"The tutor could not answer: {exc}")
        except Exception:
            log.exception("tutor reply crashed")
            await self._error("Internal error while answering.")
        finally:
            if speaker is not None and not speaker.done():
                speaker.cancel()
                await asyncio.gather(speaker, return_exceptions=True)
            # From here on the reply is final: a new turn waits for it instead of cancelling.
            self._generating = False
            if reply.sentences:
                await asyncio.to_thread(self._save_assistant_turn, reply, ctx, timing)
            with contextlib.suppress(Exception):
                await self._send({"type": "tutor.turn_end", "turn_id": idx})

    async def _speak(
        self, idx: int, queue: asyncio.Queue[Sentence | None], timing: TurnTiming
    ) -> None:
        """Synthesizes the sentences in order and sends each one as soon as it is ready."""
        assert self._c.tts is not None
        while (sentence := await queue.get()) is not None:
            start = time.perf_counter()
            try:
                pcm = await self._c.tts.synthesize(sentence.text)
            except Exception:
                log.exception("tts failed", extra={"idx": sentence.idx})
                continue  # the text is already on screen; skip its audio
            if timing.tts_first_audio_ms is None:
                timing.tts_first_audio_ms = _ms_since(start)
            await self._send_bytes(pack_audio_frame(idx, sentence.idx, pcm))
            if timing.end_to_first_audio_ms is None:
                timing.end_to_first_audio_ms = _ms_since(timing.received_at)

    def _save_assistant_turn(self, reply: Reply, ctx: CallContext, timing: TurnTiming) -> None:
        text = " ".join(s.text for s in reply.sentences)
        reply.db_turn_id = self._c.store.add_turn(self.session_id, reply.idx, "assistant", text)
        metrics = TurnMetrics(
            turn_id=reply.db_turn_id,
            stt_ms=timing.stt_ms,
            llm_first_token_ms=ctx.record.first_token_ms if ctx.record else None,
            llm_first_sentence_ms=timing.llm_first_sentence_ms,
            tts_first_audio_ms=timing.tts_first_audio_ms,
            end_to_first_audio_ms=timing.end_to_first_audio_ms,
            client_end_to_audio_ms=reply.client_latency_ms,
            hold_ms=timing.hold_ms,
        )
        self._c.store.add_turn_metrics(metrics)
        log.info("turn metrics", extra=metrics.model_dump(exclude={"turn_id"}))

    async def _apply_barge_in(self, reply: Reply) -> None:
        """Marks an interrupted reply and drops the sentences the learner never heard."""
        if reply.heard is None:
            return
        heard = reply.sentences[: reply.heard]
        if len(heard) < len(reply.sentences):
            assert self._tutor is not None
            self._tutor.trim_last_reply(heard)
        log.info(
            "barge-in", extra={"turn": reply.idx, "heard": len(heard), "sent": len(reply.sentences)}
        )
        if reply.db_turn_id is not None:
            await asyncio.to_thread(
                self._c.store.update_turn,
                reply.db_turn_id,
                " ".join(s.text for s in heard),
                interrupted=True,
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

    async def _send_bytes(self, data: bytes) -> None:
        async with self._send_lock:
            await self._ws.send_bytes(data)

    async def _error(self, message: str) -> None:
        with contextlib.suppress(Exception):
            await self._send({"type": "error", "message": message})

    async def _shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cancel_hold()
        if self._stt_task is not None and not self._stt_task.done():
            self._stt_task.cancel()
            await asyncio.gather(self._stt_task, return_exceptions=True)
        await self._cancel_reply()
        if self._tutor is not None:
            await self._tutor.close()
            await asyncio.to_thread(self._c.store.end_session, self.session_id)
