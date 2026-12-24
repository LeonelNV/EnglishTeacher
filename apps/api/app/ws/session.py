"""WebSocket endpoint for a conversation session (PLAN_V1.md, section 6).

A learner turn arrives as audio (binary frames, then `user.speech_end`) or as
`user.text`. Audio goes through STT; the tutor streams its reply sentence by
sentence (`tutor.sentence`), and each sentence is synthesized and sent as a binary
audio frame while the next one is still being generated.

Barge-in: `user.speech_start` cancels the reply in progress (LLM and TTS). The
client says which sentences it had already played; the rest is dropped from the
history and the stored turn.

Resume (PLAN_V2.md, section 4.3): a call cut off by `session.pause` (phone locked) or
by a lost connection continues on a new socket opened with `?resume=<session_id>`,
within RESUME_WINDOW_S: same session, history reloaded from the database. If the old
socket is still open (a half-dead mobile connection), the new one takes over.

Lessons (PLAN_V2.md, section 6; app/services/lessons.py): the warm-up is a normal
conversation. Once it is over, a reply is made of parts: scripted ones (the
explanation, the drills, the feedback) and ones the tutor model writes. From the
explanation on, each learner answer is a drill answer: transcribed word for word,
graded, and never sent to the error analysis.
"""

import asyncio
import contextlib
import logging
import statistics
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.types import Message

from app.audio import MAX_TURN_BYTES, STT_SAMPLE_RATE, TTS_SAMPLE_RATE, pack_audio_frame
from app.logging_config import session_id_var, turn_id_var
from app.models import DrillAttempt, LessonSession, SkillObservation, TurnMetrics
from app.providers.llm import LLMError
from app.providers.stt import Word
from app.services.audio_log import AudioLog
from app.services.container import Container
from app.services.lessons import (
    Ask,
    Attempt,
    DrillEval,
    DrillEvaluator,
    Lesson,
    LessonPlanner,
    PlanDrill,
    Say,
    Segment,
    choose_skills,
    lesson_passed,
    next_review,
    targets_for,
)
from app.services.llm_client import CallContext
from app.services.profile import profile_summary, session_summary
from app.services.roleplay import GoalTracker, Scene
from app.services.scenarios import (
    FREE_TALK_LEVEL,
    Scenario,
    level_settings,
    levels,
    scenarios,
    unused_phrases,
)
from app.services.sentence_parser import Sentence
from app.services.turn_taking import looks_unfinished
from app.services.tutor import CALL_RESUMED, Tutor
from app.ws.analysis import VERBATIM_PROMPT, AnswerAnalysis, AnswerPart
from app.ws.protocol import (
    ClientMetrics,
    LessonRepeat,
    LessonSkipWarmup,
    Pong,
    SessionEnd,
    SessionPause,
    SessionStart,
    UserSpeechEnd,
    UserSpeechStart,
    UserText,
    client_message_adapter,
)

router = APIRouter()
log = logging.getLogger(__name__)

_MAX_STT_CONTEXT_CHARS = 600
# Single-user app for now: every session belongs to the same learner profile.
USER_ID = "local"
# A resumed socket waits this long for the old one of the same call to shut down.
TAKEOVER_TIMEOUT_S = 5.0
# Close code for a socket replaced by a resumed one (application range 4000-4999).
CLOSE_TAKEN_OVER = 4000
# Lesson: tries at writing the plan, and how long "skip warm-up" waits for it.
PLAN_TRIES = 2
PLAN_WAIT_S = 30.0
LESSON_FAILED = "Sorry, I couldn't prepare the lesson. Let's keep talking."
# Drill result -> (correct, severity) of the skill observation it records.
_DRILL_OBSERVATION: dict[str, tuple[bool, int | None]] = {
    "correct": (True, None),
    "partially_correct": (False, 1),
    "incorrect": (False, 2),
}


@router.websocket("/ws/session")
async def session_ws(ws: WebSocket) -> None:
    await ws.accept()
    container: Container = ws.app.state.container
    live: dict[str, ConversationSession] | None = getattr(ws.app.state, "live_sessions", None)
    if live is None:
        live = ws.app.state.live_sessions = {}
    resume = ws.query_params.get("resume") or None
    await ConversationSession(ws, container, live, resume).run()


def _utc(value: datetime) -> datetime:
    """SQLite gives naive datetimes back: they were stored in UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _running(task: asyncio.Task[None] | None) -> bool:
    return task is not None and not task.done()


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
class Speech:
    """The audio of one sentence, being made: (PCM16, ms it took)."""

    idx: int
    audio: asyncio.Task[tuple[bytes, float]]


@dataclass
class Reply:
    idx: int
    sentences: list[Sentence] = field(default_factory=list)  # sent to the client
    db_turn_id: int | None = None
    heard: int | None = None  # set by barge-in: how many sentences the learner heard
    client_latency_ms: float | None = None
    # Roleplay or lesson: Aria closes the call in this reply (the app hangs up after it).
    closing: bool = False
    # Index of the first sentence of each part of the reply (a lesson's explanation:
    # the last part is the first drill).
    part_starts: list[int] = field(default_factory=list)


# What a reply says: its parts, or a coroutine that decides them first (a drill answer
# is graded before Aria replies).
ReplySource = list[Segment] | Callable[["Reply"], Awaitable[list[Segment]]]


class ConversationSession:
    def __init__(
        self,
        ws: WebSocket,
        container: Container,
        live: dict[str, "ConversationSession"] | None = None,
        resume: str | None = None,
    ) -> None:
        self._ws = ws
        self._c = container
        self._send_lock = asyncio.Lock()
        # A resumed call keeps its id: the analysis and the audio log below use it.
        self.session_id = resume or uuid.uuid4().hex
        # Live calls by session id (shared by all sockets): a resumed call takes over.
        self._live: dict[str, ConversationSession] = live if live is not None else {}
        self._resume_id = resume
        self._resumed = False
        self._stop_requested = asyncio.Event()  # a resumed socket replaces this one
        self._stopped = asyncio.Event()  # set once `run` has shut down
        # Network round trip: ping id -> send time, and the measured trips (ms).
        self._pings: dict[int, float] = {}
        self._rtts: list[float] = []
        self._ping_task: asyncio.Task[None] | None = None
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
        # The learner's answer so far (its turns since Aria's last reply), for the analysis.
        self._answer_parts: list[AnswerPart] = []
        # What Aria had said before the answer, when it was taken back from the analysis
        # (the reply that followed it was never heard).
        self._answer_tutor_text: str | None = None
        self._learner_speaking = False  # between user.speech_start and user.speech_end
        self._analysis = AnswerAnalysis(
            container, self.session_id, USER_ID, self._send, self._conversation_idle
        )
        # Roleplay: the scene's progress and the goal checks still running.
        self._scene: Scene | None = None
        self._goal_tracker: GoalTracker | None = None
        self._goal_tasks: set[asyncio.Task[None]] = set()
        # Aria's voice speed for this call, relative to TTS_SPEED (a roleplay's level).
        self._speech_speed = 1.0
        # Lesson: its state and row, the plan being written, the answer to the current
        # drill not graded yet, and the closing step (spaced review) once practice ends.
        self._lesson: Lesson | None = None
        self._lesson_row: LessonSession | None = None
        self._plan_task: asyncio.Task[None] | None = None
        self._skip_task: asyncio.Task[None] | None = None
        self._lesson_end: asyncio.Task[None] | None = None
        self._drill_parts: list[AnswerPart] = []
        self._reviews: dict[str, dict[str, Any]] = {}
        self._test = False
        self._evaluator = DrillEvaluator(container.drill_llm) if container.drill_llm else None

    async def run(self) -> None:
        if self._resume_id is not None and not await self._take_over(self._resume_id):
            await self._error("This call can't be continued anymore.", code="resume_failed")
            with contextlib.suppress(Exception):
                await self._ws.close()
            self._stopped.set()
            return
        self._live[self.session_id] = self
        session_id_var.set(self.session_id)
        log.info("ws connected", extra={"resumed": self._resumed})
        if self._c.settings.ping_interval_s > 0:
            self._ping_task = asyncio.create_task(self._ping_loop())
        await self._send(
            {
                "type": "session.ready",
                "session_id": self.session_id,
                "resumed": self._resumed,
                "audio": {
                    "input": self._c.stt is not None,
                    "output": self._c.tts is not None,
                    "input_sample_rate": STT_SAMPLE_RATE,
                    "output_sample_rate": TTS_SAMPLE_RATE,
                },
                "roleplay": {"end_after_s": self._c.settings.roleplay_end_after_s},
            }
        )
        try:
            while True:
                message = await self._receive()
                if message is None or message["type"] == "websocket.disconnect":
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
            self._stopped.set()

    async def _take_over(self, session_id: str) -> bool:
        """Prepares to continue `session_id`: stops its old socket if still open, then
        checks it can be resumed. False: unknown, or cut off too long ago."""
        old = self._live.get(session_id)
        if old is not None:
            log.info("resumed call takes over its old socket", extra={"session_id": session_id})
            await old.stop(TAKEOVER_TIMEOUT_S)
        row = await asyncio.to_thread(self._c.store.get_session, session_id)
        if row is None:
            return False
        if row.ended_at is not None:
            idle = (datetime.now(UTC) - _utc(row.ended_at)).total_seconds()
            if idle > self._c.settings.resume_window_s:
                log.info("too late to resume", extra={"session_id": session_id, "idle_s": idle})
                return False
        turns = await asyncio.to_thread(self._c.store.turns, session_id)
        self._next_turn = max((t.idx for t in turns), default=-1) + 1
        self._resumed = True
        return True

    async def stop(self, wait_s: float) -> None:
        """Closes this socket (a resumed one replaces it) and waits for its shutdown.
        The client may be gone without closing, so this doesn't wait for its frames."""
        self._stop_requested.set()
        with contextlib.suppress(Exception):
            await self._ws.close(code=CLOSE_TAKEN_OVER)
        try:
            await asyncio.wait_for(self._stopped.wait(), wait_s)
        except TimeoutError:
            log.warning("old socket did not shut down in time", extra={"wait_s": wait_s})

    async def _receive(self) -> Message | None:
        """The next frame from the client, or None once `stop` was called."""
        receive = asyncio.ensure_future(self._ws.receive())
        stop = asyncio.ensure_future(self._stop_requested.wait())
        await asyncio.wait({receive, stop}, return_when=asyncio.FIRST_COMPLETED)
        stop.cancel()
        if receive.done():
            return receive.result()
        receive.cancel()
        await asyncio.gather(receive, return_exceptions=True)
        return None

    async def _ping_loop(self) -> None:
        """Measures the network round trip (and keeps an idle connection alive)."""
        ping_id = 0
        while True:
            await asyncio.sleep(self._c.settings.ping_interval_s)
            self._pings = {ping_id: time.perf_counter()}  # a lost ping is forgotten
            try:
                await self._send({"type": "ping", "id": ping_id})
            except Exception:
                return
            ping_id += 1

    def _pong(self, msg: Pong) -> None:
        sent = self._pings.pop(msg.id, None)
        if sent is not None:
            self._rtts.append(_ms_since(sent))

    def rtt_ms(self) -> float | None:
        """Median network round trip of this connection."""
        return round(statistics.median(self._rtts), 1) if self._rtts else None

    # --- incoming ---------------------------------------------------------

    async def _handle_text(self, raw: str) -> bool:
        """Returns False when the session should close."""
        try:
            msg = client_message_adapter.validate_json(raw)
        except ValidationError as exc:
            await self._error(f"invalid message: {exc.errors()[0]['msg']}")
            return True

        if isinstance(msg, SessionStart):
            await self._start(msg)
        elif isinstance(msg, Pong):
            self._pong(msg)
        elif isinstance(msg, UserText):
            await self._user_text(msg.text)
        elif isinstance(msg, UserSpeechStart):
            await self._speech_start(msg)
        elif isinstance(msg, UserSpeechEnd):
            await self._speech_end()
        elif isinstance(msg, ClientMetrics):
            await self._client_metrics(msg)
        elif isinstance(msg, SessionEnd):
            await self._finish_call()
            await self._shutdown()  # persist before closing, so the client sees a final state
            await self._ws.close()
            return False
        elif isinstance(msg, SessionPause):
            await self._pause(msg)
            return False
        elif isinstance(msg, LessonSkipWarmup):
            await self._skip_warmup(msg)
        elif isinstance(msg, LessonRepeat):
            self._repeat_drill()
        return True

    async def _start(self, msg: SessionStart) -> None:
        if self._tutor is not None:
            await self._error("session already started")
            return
        store = self._c.store
        topic, test, scenario_id = msg.topic, msg.test, msg.scenario_id
        mode: str = msg.mode
        level_id: str | None = msg.level
        row = await asyncio.to_thread(store.get_session, self.session_id) if self._resumed else None
        if row is not None:
            topic, test, mode, scenario_id = row.topic, row.is_test, row.mode, row.scenario_id
            level_id = row.level
        scenario: Scenario | None = None
        level = level_settings(level_id)
        if mode == "roleplay":
            found = scenarios().get(scenario_id or "")
            if found is None:
                await self._error("Unknown roleplay scenario.", code="unknown_scenario")
                return
            scenario = found.at(level.id)
            self._speech_speed = level.speech_speed
            topic = None
        if mode == "lesson":
            topic = None
        if row is not None:
            await asyncio.to_thread(store.reopen_session, self.session_id)
        else:
            await asyncio.to_thread(
                store.create_session,
                self.session_id,
                topic,
                test,
                msg.origin,
                mode,
                scenario.id if scenario else None,
                level.id if scenario else None,
            )
        self._analysis.update_profile = not test
        self._test = test
        if mode == "lesson":
            await self._prepare_lesson(resumed=row is not None)
        if scenario is not None:
            self._scene = Scene(
                scenario,
                level=level,
                met=row.goals_met.split(",") if row is not None and row.goals_met else [],
                twist_used=row.twist_used if row is not None else False,
            )
            if self._c.goals_llm is not None:
                self._goal_tracker = GoalTracker(self._c.goals_llm, scenario, self._c.persona.name)
        s = self._c.settings
        states = await asyncio.to_thread(store.skill_states, USER_ID)
        profile = profile_summary(states)
        self._tutor = Tutor(
            llm=self._c.tutor_llm,
            summarizer=self._c.background_llm,
            persona=self._c.persona,
            history_turns=s.history_turns,
            topic=topic,
            profile_summary=profile,
            session_id=self.session_id,
            first_token_timeout=s.tutor_first_token_timeout_s,
            on_summary=self._store_history_summary,
            scene=self._scene,
            lesson=self._lesson,
        )
        note: str | None = None
        if row is not None:
            turns = await asyncio.to_thread(store.turns, self.session_id)
            self._tutor.restore(
                [(t.role, t.text) for t in turns], row.history_summary, row.history_summarized_upto
            )
            # The learner's last answer was never replied to: answer it. Otherwise
            # Aria welcomes them back.
            last = self._tutor.history[-1].role if self._tutor.history else None
            note = None if last == "user" else CALL_RESUMED
        log.info(
            "session resumed" if row is not None else "session started",
            extra={
                "mode": mode,
                "scenario": scenario.id if scenario else None,
                "level": level.id if scenario else None,
                "lesson": self._lesson.skills if self._lesson else None,
                "topic": topic,
                "profile": profile is not None,
                "test": test,
            },
        )
        if self._scene is not None:
            await self._send(self._scene.update())
        if self._lesson is not None:
            await self._send(self._lesson.update(datetime.now(UTC)))
        if not msg.reply:
            return
        if scenario is not None and row is None:
            self._start_reply(TurnTiming(), scripted=scenario.opening_line)
        else:
            self._start_reply(TurnTiming(), note)

    async def _store_history_summary(self, summary: str, upto: int) -> None:
        await asyncio.to_thread(self._c.store.set_history_summary, self.session_id, summary, upto)

    async def _pause(self, msg: SessionPause) -> None:
        """The app went to the background: drop what the learner didn't hear and stop
        (the call can be resumed)."""
        reply = self._replies.get(msg.turn_id) if msg.turn_id is not None else None
        if reply is None and self._generating:
            reply = self._current_reply
        if reply is not None:
            reply.heard = 0 if msg.played_idx is None else msg.played_idx + 1
        await self._cancel_reply()
        if reply is not None:
            await self._apply_barge_in(reply)
        log.info("call paused")
        await self._shutdown()
        with contextlib.suppress(Exception):
            await self._ws.close()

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
        self._learner_speaking = True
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
            if reply.heard == 0 and reply is self._current_reply:
                self._take_back_answer()
        await self._cancel_reply()
        if reply is not None:
            await self._apply_barge_in(reply)

    async def _speech_end(self) -> None:
        self._learner_speaking = False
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
        # A drill answer is transcribed word for word: the conversation model tidies the
        # learner's grammar, which is just what the drill checks.
        literal = self._c.analysis_stt if self._drill_answers() else None
        start = time.perf_counter()
        try:
            if literal is not None:
                transcript = await literal.transcribe(pcm, VERBATIM_PROMPT)
            else:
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
                "model": (
                    self._c.settings.analysis_stt_model
                    if transcript.first_pass is not None or literal is not None
                    else self._c.settings.whisper_model
                ),
                "text": transcript.text,
                "context": context,
                "context_used": use_context,
                "stt_ms": timing.stt_ms,
                "words": [[w.text, round(w.probability, 3)] for w in transcript.words],
            }
            if transcript.first_pass is not None:
                record["first_pass"] = transcript.first_pass
            await self._save_audio(self._audio_log, pcm, record)
        audio = (pcm, transcript.words, timing.received_at - transcript.audio_ms / 1000)
        if seq != self._speech_seq:
            # The learner is talking again: store this part and answer after the next one.
            if text:
                await self._add_user_turn(text, audio)
                self._deferred_user_turn = True
                log.info("learner kept talking; reply deferred")
            return
        if not text and not self._deferred_user_turn:
            # Nothing intelligible: the client goes back to listening.
            await self._send({"type": "transcript.user", "turn_id": None, "text": ""})
            return
        await self._cancel_reply()
        if text:
            await self._add_user_turn(text, audio)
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

    def _conversation_idle(self) -> bool:
        """True while the conversation leaves the GPU alone: Aria's reply is synthesized
        and the learner is not taking a turn. The analysis transcribes only then."""
        return not (
            self._learner_speaking
            or self._generating
            or _running(self._stt_task)
            or _running(self._hold_task)
        )

    def _cancel_hold(self) -> None:
        if self._hold_task is not None and not self._hold_task.done():
            self._hold_task.cancel()
        self._hold_task = None

    def _last_reply_heard(self) -> str:
        """The part of Aria's last reply that the learner heard."""
        if not self._replies:
            return ""
        last = self._replies[max(self._replies)]
        heard = last.sentences if last.heard is None else last.sentences[: last.heard]
        return " ".join(s.text for s in heard)

    def _stt_context(self) -> str:
        """What was said right before this learner turn: the part of Aria's last reply
        the learner heard, then their own earlier fragments of the same answer."""
        context = " ".join(p for p in (self._last_reply_heard(), *self._learner_since_reply) if p)
        if len(context) > _MAX_STT_CONTEXT_CHARS:  # Whisper keeps ~220 prompt tokens
            context = context[-_MAX_STT_CONTEXT_CHARS:].split(" ", 1)[-1]
        return context

    async def _save_audio(self, audio_log: AudioLog, pcm: bytes, record: dict[str, Any]) -> None:
        try:
            await asyncio.to_thread(audio_log.save, pcm, record)
        except OSError:
            log.exception("could not save the turn audio")

    async def _add_user_turn(
        self, text: str, audio: tuple[bytes, list[Word], float] | None = None
    ) -> None:
        """`audio`: the fragment's PCM, its words and when it started (voice turns)."""
        assert self._tutor is not None
        idx = self._take_turn_idx()
        self._tutor.add_user_message(text)
        self._learner_since_reply.append(text)
        db_id = await asyncio.to_thread(self._c.store.add_turn, self.session_id, idx, "user", text)
        part = AnswerPart(turn_db_id=db_id, turn_idx=idx, text=text)
        if audio is not None:
            part.pcm, part.words, part.started_at = audio[0], list(audio[1]), audio[2]
        self._answer_parts.append(part)
        await self._send({"type": "transcript.user", "turn_id": idx, "text": text})

    def _drill_answers(self) -> bool:
        return self._lesson is not None and self._lesson.answers_are_drills

    def _hand_over_answer(
        self, after: asyncio.Task[None] | None, tutor_text: str, drill: bool = False
    ) -> None:
        """Sends the learner's answer so far to the background analysis. `drill`: it is
        a drill answer: kept to be graded instead."""
        parts, self._answer_parts = self._answer_parts, []
        if drill:
            self._drill_parts.extend(parts)
            self._answer_tutor_text = None
            return
        if self._answer_tutor_text is not None:
            tutor_text, self._answer_tutor_text = self._answer_tutor_text, None
        self._analysis.submit(parts, tutor_text, after)
        if parts and self._goal_tracker is not None:
            task = asyncio.create_task(self._track_goals(parts, tutor_text))
            self._goal_tasks.add(task)
            task.add_done_callback(self._goal_tasks.discard)

    async def _track_goals(self, parts: list[AnswerPart], tutor_text: str) -> None:
        """Roleplay: checks which pending goals the answer reached (in parallel with
        Aria's reply) and tells the app."""
        assert self._scene is not None and self._goal_tracker is not None
        turn_id_var.set(None)  # a background check, not part of the reply's turn
        scene = self._scene
        answer = " ".join(p.text for p in parts)
        ctx = CallContext(session_id=self.session_id, turn_idx=parts[-1].turn_idx)
        try:
            met = await self._goal_tracker.check(tutor_text, answer, scene.pending(), ctx)
        except Exception as exc:
            log.warning("goal check failed", extra={"error": str(exc)})
            return
        new = scene.mark(met)
        if not new:
            return
        log.info(
            "goals met",
            extra={"goals": new, "met": len(scene.met), "of": len(scene.scenario.goals)},
        )
        await asyncio.to_thread(
            self._c.store.set_scene_state, self.session_id, scene.met, scene.twist_used
        )
        with contextlib.suppress(Exception):
            await self._send(scene.update())

    async def _wait_for_goals(self, timeout_s: float) -> None:
        if self._goal_tasks:
            await asyncio.wait(set(self._goal_tasks), timeout=timeout_s)

    def _take_back_answer(self) -> None:
        """The learner talked over a reply they heard none of: they are still answering."""
        taken = self._analysis.take_back()
        if taken is None:
            return
        parts, tutor_text = taken
        self._answer_parts = parts + self._answer_parts
        self._answer_tutor_text = tutor_text
        log.info("answer continues after an unheard reply", extra={"parts": len(parts)})

    async def _finish_call(self) -> None:
        """On hang-up: analyze the last answer, wait a little for pending analyses and
        send the session summary."""
        if self._tutor is None or not (
            self._analysis.enabled or self._scene is not None or self._lesson is not None
        ):
            return
        self._cancel_hold()
        await self._cancel_reply()
        self._hand_over_answer(None, self._last_reply_heard(), drill=self._drill_answers())
        wait_s = self._c.settings.summary_wait_s
        await asyncio.gather(self._analysis.drain(wait_s), self._wait_for_goals(wait_s))
        store = self._c.store
        errors, observations, fluency, row = await asyncio.gather(
            asyncio.to_thread(store.session_errors, self.session_id),
            asyncio.to_thread(store.session_observations, self.session_id),
            asyncio.to_thread(store.session_fluency, self.session_id),
            asyncio.to_thread(store.get_session, self.session_id),
        )
        # Counted in the database: a resumed call includes the answers before the cut.
        answers = row.answers if row is not None else self._analysis.answers
        summary = session_summary(errors, observations, fluency, answers)
        if self._scene is not None:
            summary["roleplay"] = await self._roleplay_summary(self._scene)
        if self._lesson is not None:
            if self._lesson_end is not None:
                await asyncio.wait({self._lesson_end}, timeout=wait_s)
            summary["lesson"] = await self._lesson_summary(self._lesson)
        await self._send({"type": "session.summary", **summary})

    async def _roleplay_summary(self, scene: Scene) -> dict[str, Any]:
        """Goals met and pending, and the scene's useful phrases the learner never said."""
        turns = await asyncio.to_thread(self._c.store.turns, self.session_id)
        said = " ".join(t.text for t in turns if t.role == "user")
        s = scene.scenario
        return {
            "scenario_id": s.id,
            "title_es": s.title_es,
            "level": scene.level.id,
            "complete": scene.complete,
            "goals": [{"id": g.id, "es": g.es, "met": g.id in scene.met} for g in s.goals],
            "phrases": [p.model_dump() for p in unused_phrases(s, said)],
        }

    async def _client_metrics(self, msg: ClientMetrics) -> None:
        reply = self._replies.get(msg.turn_id)
        if reply is None:
            return
        reply.client_latency_ms = msg.end_to_audio_ms
        if reply.db_turn_id is not None:
            await asyncio.to_thread(
                self._c.store.set_client_latency, reply.db_turn_id, msg.end_to_audio_ms
            )

    # --- lesson ---------------------------------------------------------------

    async def _prepare_lesson(self, resumed: bool) -> None:
        """Picks what the lesson teaches (or reloads a cut-off lesson) and starts
        writing its plan in the background, during the warm-up."""
        store, s = self._c.store, self._c.settings
        row = await asyncio.to_thread(store.get_lesson, self.session_id) if resumed else None
        if row is not None:
            self._lesson = Lesson.from_row(row, s.lesson_warmup_s, s.lesson_drills)
        else:
            states, reviews, errors = await asyncio.gather(
                asyncio.to_thread(store.skill_states, USER_ID),
                asyncio.to_thread(store.skill_reviews, USER_ID),
                asyncio.to_thread(store.user_errors, USER_ID),
            )
            now = datetime.now(UTC)
            targets = targets_for(choose_skills(states, reviews, now, s.lesson_skills), errors)
            scores = {st.skill: st.score for st in states}
            for target in targets:  # for "before and after" in the summary
                target.score_before = scores.get(target.skill)
            self._lesson = Lesson(targets, s.lesson_warmup_s, s.lesson_drills, started_at=now)
            row = LessonSession(session_id=self.session_id, target_skills="")
            row = await asyncio.to_thread(store.create_lesson, self._lesson.to_row(row))
        self._lesson_row = row
        if self._lesson.plan is None:
            self._plan_task = asyncio.create_task(self._make_plan(self._lesson))

    async def _make_plan(self, lesson: Lesson) -> None:
        turn_id_var.set(None)  # a background call, not part of a turn
        if self._c.lesson_llm is None:
            return
        planner = LessonPlanner(self._c.lesson_llm, self._c.persona.name)
        level = levels()[FREE_TALK_LEVEL]
        for attempt in range(1, PLAN_TRIES + 1):
            try:
                plan = await planner.plan(
                    lesson.targets,
                    level,
                    self._c.settings.lesson_drills,
                    CallContext(session_id=self.session_id),
                )
            except Exception as exc:  # LLMError, BudgetExceeded, an unusable plan...
                log.warning("lesson plan failed", extra={"attempt": attempt, "error": str(exc)})
                continue
            lesson.plan = plan
            log.info("lesson plan ready", extra={"drills": len(plan.drills)})
            await self._save_lesson()
            with contextlib.suppress(Exception):
                await self._send(lesson.update(datetime.now(UTC)))
            return
        await self._error(LESSON_FAILED, code="lesson_failed")

    async def _save_lesson(self) -> None:
        if self._lesson is None or self._lesson_row is None:
            return
        row = self._lesson.to_row(self._lesson_row)
        try:
            await asyncio.to_thread(self._c.store.save_lesson, row)
        except Exception:
            log.exception("could not store the lesson state")

    def _schedule_lesson_save(self) -> None:
        task = asyncio.create_task(self._save_lesson())
        self._goal_tasks.add(task)  # kept alive and awaited like the goal checks
        task.add_done_callback(self._goal_tasks.discard)

    async def _skip_warmup(self, msg: LessonSkipWarmup) -> None:
        """ "Skip warm-up": stop Aria (like barge-in) and go to the explanation, once
        the plan is ready."""
        lesson = self._lesson
        if lesson is None or lesson.phase != "warmup" or lesson.skip:
            return
        lesson.skip = True
        log.info("warm-up skipped", extra={"plan_ready": lesson.plan is not None})
        reply = self._replies.get(msg.turn_id) if msg.turn_id is not None else None
        if reply is None and self._generating:
            reply = self._current_reply
        if reply is not None:
            reply.heard = 0 if msg.played_idx is None else msg.played_idx + 1
        self._speech_seq += 1  # a pending transcription must not answer on top of this
        self._cancel_hold()
        await self._cancel_reply()
        if reply is not None:
            await self._apply_barge_in(reply)
        await self._send(lesson.update(datetime.now(UTC)))
        self._skip_task = asyncio.create_task(self._explain_when_ready(lesson))

    def _repeat_drill(self) -> None:
        """ "Repeat": Aria says the current exercise again. Ignored unless the call is
        quiet (no reply, no learner turn in progress, nothing waiting for an answer), so
        it never takes the place of a reply."""
        line = self._lesson.repeat_line() if self._lesson is not None else None
        if (
            line is None
            or not self._conversation_idle()
            or self._answer_parts
            or self._deferred_user_turn
        ):
            log.info("repeat ignored", extra={"has_drill": line is not None})
            return
        self._start_reply(TurnTiming(), scripted=line)

    async def _explain_when_ready(self, lesson: Lesson) -> None:
        if lesson.plan is None and self._plan_task is not None:
            await asyncio.wait({self._plan_task}, timeout=PLAN_WAIT_S)
        if self._closed or lesson.phase != "warmup" or lesson.plan is None:
            return  # no plan (LESSON_FAILED was sent): the chat goes on
        await self._cancel_reply()
        self._start_reply(TurnTiming())

    async def _after_explanation(self, reply: Reply) -> None:
        """At the end of the reply with the explanation (heard or talked over), the
        practice starts: what the learner says next answers the first drill.

        The reply is synthesized long before it is heard, so the update says from which
        sentence on it applies (`starts_at`: the first drill): the app keeps the rule
        card until Aria gets there."""
        lesson = self._lesson
        if lesson is None or not lesson.explanation_done(datetime.now(UTC)):
            return
        await self._save_lesson()
        update = lesson.update(datetime.now(UTC))
        if reply.part_starts and reply.part_starts[-1] < len(reply.sentences):
            update["starts_at"] = {"turn_id": reply.idx, "idx": reply.part_starts[-1]}
        with contextlib.suppress(Exception):
            await self._send(update)

    async def _grade_answer(self, reply: Reply) -> list[Segment]:
        """Grades the answer to the current drill, records it and returns Aria's reply
        (feedback, then another try, the next drill or the wrap-up)."""
        lesson = self._lesson
        assert lesson is not None
        drill = lesson.current_drill
        if drill is None:
            return [Ask()]
        parts = list(self._drill_parts)
        answer = " ".join(p.text for p in parts).strip()
        graded: DrillEval | None = None
        if self._evaluator is not None:
            ctx = CallContext(session_id=self.session_id, turn_idx=reply.idx)
            level = levels()[FREE_TALK_LEVEL]
            try:
                graded = await self._evaluator.evaluate(
                    drill, answer, lesson.attempt, level, ctx, praise=lesson.next_praise()
                )
            except Exception as exc:  # LLMError, BudgetExceeded...
                log.warning("drill evaluation failed", extra={"error": str(exc)})
        # Graded (or given up on): a later answer is a new one. A reply cancelled while
        # grading keeps the parts: the learner was still answering.
        self._drill_parts = []
        tried = len(lesson.attempts)
        now = datetime.now(UTC)
        segments = lesson.advance(graded, answer, now)
        log.info(
            "drill graded",
            extra={
                "drill": lesson.drill_idx,
                "result": graded.result if graded else None,
                "phase": lesson.phase,
            },
        )
        if graded is not None and len(lesson.attempts) > tried:
            await self._record_attempt(lesson.attempts[-1], drill, graded, parts)
        reply.closing = lesson.closing
        await self._save_lesson()
        with contextlib.suppress(Exception):
            await self._send(lesson.update(now))
        if lesson.phase == "wrap_up" and self._lesson_end is None:
            self._lesson_end = asyncio.create_task(self._complete_lesson(lesson))
        return segments

    async def _record_attempt(
        self, attempt: Attempt, drill: PlanDrill, graded: DrillEval, parts: list[AnswerPart]
    ) -> None:
        """Stores the attempt; a first try also counts for the skill's score."""
        assert self._lesson_row is not None and self._lesson_row.id is not None
        turn_id = parts[-1].turn_db_id if parts else None
        row = DrillAttempt(
            lesson_id=self._lesson_row.id,
            session_id=self.session_id,
            turn_id=turn_id,
            skill=drill.skill,
            drill_n=attempt.n,
            drill_type=drill.type,
            prompt=drill.instruction,
            expected=drill.expected,
            answer=attempt.answer,
            result=attempt.result,
            uses_skill=graded.uses_skill,
            feedback=graded.feedback_en,
            feedback_es=graded.feedback_es,
            attempt_n=attempt.attempt,
        )
        store = self._c.store
        try:
            await asyncio.to_thread(store.add_drill_attempt, row)
            if attempt.attempt == 1 and turn_id is not None:
                correct, severity = _DRILL_OBSERVATION[attempt.result]
                targets = self._lesson.targets if self._lesson else []
                area = next((t.area for t in targets if t.skill == drill.skill), "")
                obs = SkillObservation(
                    user_id=USER_ID,
                    session_id=self.session_id,
                    turn_id=turn_id,
                    skill=drill.skill,
                    area=area or "grammar",
                    correct=correct,
                    severity=severity,
                    score_after=0,
                )
                await asyncio.to_thread(
                    store.observe_skill, obs, self._c.settings.skill_alpha, not self._test
                )
        except Exception:
            log.exception("could not store the drill attempt")

    async def _complete_lesson(self, lesson: Lesson) -> None:
        """The practice is over: each skill moves up a box or back to box 1 (spaced
        review). Waits for the warm-up's analyses: an error there fails the lesson."""
        turn_id_var.set(None)
        s, store = self._c.settings, self._c.store
        await self._analysis.drain(s.summary_wait_s)
        errors, reviews = await asyncio.gather(
            asyncio.to_thread(store.session_errors, self.session_id),
            asyncio.to_thread(store.skill_reviews, USER_ID),
        )
        box_of = {r.skill: r.box for r in reviews}
        assert lesson.plan is not None
        now = datetime.now(UTC)
        all_passed = True
        for target in lesson.targets:
            firsts = [
                result
                for drill, result in zip(lesson.plan.drills, lesson.first_results, strict=False)
                if drill.skill == target.skill
            ]
            warmup_errors = sum(1 for e in errors if e.skill == target.skill)
            passed = lesson_passed(firsts, warmup_errors, s.lesson_pass_ratio)
            box, due = next_review(box_of.get(target.skill), passed, now, s.lesson_review_days)
            all_passed = all_passed and passed
            self._reviews[target.skill] = {
                "box": box,
                "next_due": due.isoformat(),
                "passed": passed,
                "warmup_errors": warmup_errors,
            }
            if not self._test:  # tests never change the learner's calendar
                await asyncio.to_thread(
                    store.set_skill_review,
                    USER_ID,
                    target.skill,
                    box,
                    due,
                    "passed" if passed else "failed",
                )
        if self._lesson_row is not None:
            self._lesson_row.passed = all_passed
            await self._save_lesson()
        log.info("lesson complete", extra={"passed": all_passed, "reviews": self._reviews})

    async def _lesson_summary(self, lesson: Lesson) -> dict[str, Any]:
        """The lesson part of the summary: each skill's score before and after and its
        next review, and each drill's result."""
        store = self._c.store
        observations, reviews = await asyncio.gather(
            asyncio.to_thread(store.session_observations, self.session_id),
            asyncio.to_thread(store.skill_reviews, USER_ID),
        )
        review_of = {r.skill: r for r in reviews}
        cards = {c.skill: c for c in lesson.plan.skills} if lesson.plan else {}
        drills = lesson.plan.drills if lesson.plan else []
        skills = []
        for t in lesson.targets:
            seen = [o.score_after for o in observations if o.skill == t.skill]
            review = self._reviews.get(t.skill)
            if review is None and (stored := review_of.get(t.skill)) is not None:
                review = {
                    "box": stored.box,
                    "next_due": _utc(stored.next_due).isoformat(),
                    "passed": None,
                }
            skills.append(
                {
                    "skill": t.skill,
                    "area": t.area,
                    "reason": t.reason,
                    "title_es": cards[t.skill].title_es if t.skill in cards else None,
                    "score_before": t.score_before,
                    "score_after": seen[-1] if seen else t.score_before,
                    "box": review["box"] if review else None,
                    "next_due": review["next_due"] if review else None,
                    "passed": review["passed"] if review else None,
                }
            )
        final: dict[int, Attempt] = {}
        tries: dict[int, int] = {}
        for a in lesson.attempts:
            final[a.n] = a
            tries[a.n] = tries.get(a.n, 0) + 1
        return {
            "complete": lesson.phase == "wrap_up",
            "starter": lesson.starter,
            "right": lesson.right,
            "done": len(lesson.first_results),
            "drills": len(drills) or lesson.drills,
            "skills": skills,
            "results": [
                {
                    "n": n,
                    "skill": drills[n - 1].skill if n <= len(drills) else final[n].skill,
                    "shown": drills[n - 1].shown if n <= len(drills) else "",
                    "result": final[n].result,
                    "first_result": lesson.first_results[n - 1]
                    if n <= len(lesson.first_results)
                    else final[n].result,
                    "tries": tries[n],
                    "answer": final[n].answer,
                }
                for n in sorted(final)
            ],
        }

    # --- tutor reply --------------------------------------------------------

    def _start_reply(
        self, timing: TurnTiming, note: str | None = None, scripted: str | None = None
    ) -> None:
        """`note`: an app note for this reply only. `scripted`: say this text instead
        of asking the model (a roleplay's opening line)."""
        lesson = self._lesson
        # Whether the answer being replied to is a drill answer: decided before the
        # lesson moves on in this reply.
        drill = self._drill_answers()
        if note is None and self._scene is not None:
            note = self._scene.take_note()  # the twist or the wrap-up, when it is due
        source: ReplySource
        if scripted is not None:
            source = [Say(scripted)]
        elif note is None and drill:
            source = self._grade_answer
        elif (
            note is None
            and lesson is not None
            and lesson.warmup_over(datetime.now(UTC))
            # After a learner turn (or "skip"): never instead of the greeting.
            and (lesson.skip or bool(self._answer_parts))
        ):
            source = lesson.start_explanation(datetime.now(UTC))
            self._schedule_lesson_save()
        else:
            source = [Ask(note)]
        self._generating = True
        self._learner_since_reply.clear()
        idx = self._take_turn_idx()
        heard_before = self._last_reply_heard()
        closing = (self._scene is not None and self._scene.closing) or (
            lesson is not None and lesson.closing
        )
        reply = Reply(idx, closing=closing)
        self._reply_task = asyncio.create_task(self._reply(reply, timing, source))
        # Analyzed once this reply is synthesized, with what Aria had said as context.
        self._hand_over_answer(self._reply_task, heard_before, drill=drill)

    async def _sentences(
        self, segments: list[Segment], ctx: CallContext, starts: list[int]
    ) -> AsyncGenerator[Sentence]:
        """The reply's sentences, part after part, numbered as one reply. `starts` gets
        the index of each part's first sentence."""
        assert self._tutor is not None
        offset = 0
        for i, segment in enumerate(segments):
            starts.append(offset)
            merge = i > 0  # the history keeps the whole reply as one entry
            source = (
                self._tutor.say(segment.text, merge)
                if isinstance(segment, Say)
                else self._tutor.respond(None, ctx, segment.note, merge)
            )
            count = 0
            async with contextlib.aclosing(source) as part:
                async for sentence in part:
                    count = sentence.idx + 1
                    yield Sentence(offset + sentence.idx, sentence.text, sentence.emotion)
            offset += count

    async def _reply(self, reply: Reply, timing: TurnTiming, source: ReplySource) -> None:
        assert self._tutor is not None
        idx = reply.idx
        self._replies[idx] = reply
        self._current_reply = reply
        turn_id_var.set(idx)
        ctx = CallContext(session_id=self.session_id, turn_idx=idx)
        llm_start = time.perf_counter()
        speech_queue: asyncio.Queue[Speech | None] = asyncio.Queue()
        speeches: list[Speech] = []
        speaker = (
            asyncio.create_task(self._speak(idx, speech_queue, timing))
            if self._c.tts is not None
            else None
        )
        try:
            segments = source if isinstance(source, list) else await source(reply)
            if self._lesson is not None and self._lesson.phase == "explanation":
                # The rule card shows up as Aria starts explaining.
                await self._send(self._lesson.update(datetime.now(UTC)))
            async with contextlib.aclosing(
                self._sentences(segments, ctx, reply.part_starts)
            ) as sentences:
                async for sentence in sentences:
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
                    if speaker is not None:
                        # Starts now, not after the sentences before it: a cloud voice
                        # makes several at once.
                        speech = Speech(sentence.idx, asyncio.create_task(self._voice(sentence)))
                        speeches.append(speech)
                        speech_queue.put_nowait(speech)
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
                for speech in speeches:
                    speech.audio.cancel()
                await asyncio.gather(speaker, *(s.audio for s in speeches), return_exceptions=True)
            # From here on the reply is final: a new turn waits for it instead of cancelling.
            self._generating = False
            if reply.sentences:
                await asyncio.to_thread(self._save_assistant_turn, reply, ctx, timing)
            await self._after_explanation(reply)
            with contextlib.suppress(Exception):
                end: dict[str, Any] = {"type": "tutor.turn_end", "turn_id": idx}
                if reply.closing:
                    end["closing"] = True
                await self._send(end)

    async def _voice(self, sentence: Sentence) -> tuple[bytes, float]:
        """The audio of a sentence and the ms it took."""
        assert self._c.tts is not None
        start = time.perf_counter()
        pcm = await self._c.tts.synthesize(sentence.text, self._speech_speed)
        return pcm, _ms_since(start)

    async def _speak(
        self, idx: int, queue: asyncio.Queue[Speech | None], timing: TurnTiming
    ) -> None:
        """Sends the audio of the sentences in order, each one as soon as it is ready."""
        while (speech := await queue.get()) is not None:
            try:
                pcm, ms = await speech.audio
            except Exception:
                log.exception("tts failed", extra={"idx": speech.idx})
                continue  # the text is already on screen; skip its audio
            if timing.tts_first_audio_ms is None:
                timing.tts_first_audio_ms = ms
            await self._send_bytes(pack_audio_frame(idx, speech.idx, pcm))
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

    async def _error(self, message: str, code: str | None = None) -> None:
        payload: dict[str, Any] = {"type": "error", "message": message}
        if code is not None:
            payload["code"] = code
        with contextlib.suppress(Exception):
            await self._send(payload)

    async def _shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._ping_task is not None:
            self._ping_task.cancel()
        if self._live.get(self.session_id) is self:
            del self._live[self.session_id]
        self._cancel_hold()
        if self._stt_task is not None and not self._stt_task.done():
            self._stt_task.cancel()
            await asyncio.gather(self._stt_task, return_exceptions=True)
        await self._cancel_reply()
        # Hung up without session.end: the last answer is still analyzed and stored.
        self._hand_over_answer(None, self._last_reply_heard(), drill=self._drill_answers())
        for task in (self._plan_task, self._skip_task):
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        if self._lesson is not None and self._lesson_row is not None:
            await self._save_lesson()
        if self._tutor is not None:
            await self._tutor.close()
            await asyncio.to_thread(self._c.store.end_session, self.session_id, self.rtt_ms())
