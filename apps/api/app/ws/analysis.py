"""Background analysis of each learner answer (PLAN_V1.md, phase 4).

An answer is everything the learner said between two of Aria's replies: one or more
fragments (they may pause long enough for the VAD to end the turn). When Aria starts
replying, the session hands the answer over. The analysis:

1. waits until that reply has been synthesized;
2. transcribes each fragment again with the literal model (the conversation model
   tidies the learner's grammar, which would hide their errors), only while the
   conversation is idle: sharing the GPU with the conversation's STT tripled its
   time (README, phase 4);
3. computes fluency, asks the analyzer LLM for errors, updates the skill profile;
4. sends `analysis.result`.

Analyses run one after another, in order. A failure is logged and never affects the
conversation.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.models import ErrorRecord, FluencyRecord
from app.providers.stt import Word
from app.services.analyzer import UNSURE_BELOW, Analysis, Analyzer
from app.services.container import Container
from app.services.fluency import FluencyStats, Fragment, fluency_stats
from app.services.lessons import demoted
from app.services.llm_client import CallContext

log = logging.getLogger(__name__)

# How often to check whether the conversation left the GPU free, and how long to wait
# for it before transcribing anyway (a learner who never stops must still get results).
IDLE_POLL_S = 0.05
IDLE_MAX_WAIT_S = 30.0

# Whisper copies the style of its prompt: a disfluent, learner-like example makes it
# keep the learner's own words. Measured with scripts/stt_eval.py (README, phase 4).
VERBATIM_PROMPT = (
    "Um, so, uh, yesterday I go to the store and, like, they was closed, you know? Hmm."
)


@dataclass
class AnswerPart:
    """One learner turn (a fragment of the answer, or a typed message)."""

    turn_db_id: int
    turn_idx: int
    text: str
    pcm: bytes | None = None
    words: list[Word] = field(default_factory=list)
    # When this fragment's audio started (time.perf_counter() seconds).
    started_at: float = 0.0


@dataclass
class _Job:
    parts: list[AnswerPart]
    tutor_text: str
    previous: asyncio.Task[None] | None
    task: asyncio.Task[None] | None = None
    started: bool = False


class AnswerAnalysis:
    def __init__(
        self,
        container: Container,
        session_id: str,
        user_id: str,
        send: Callable[[dict[str, Any]], Awaitable[None]],
        conversation_idle: Callable[[], bool] = lambda: True,
    ) -> None:
        self._c = container
        self._conversation_idle = conversation_idle
        self._session_id = session_id
        self._user_id = user_id
        self._send = send
        # False for benchmark and test sessions: their answers leave the scores alone.
        self.update_profile = True
        llm = container.analyzer_llm
        self._analyzer = Analyzer(llm) if llm is not None else None
        self._last: asyncio.Task[None] | None = None
        self._last_job: _Job | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self.answers = 0

    @property
    def enabled(self) -> bool:
        return self._analyzer is not None

    def submit(
        self, parts: list[AnswerPart], tutor_text: str, after: asyncio.Task[None] | None
    ) -> None:
        if not parts or self._analyzer is None:
            return
        job = _Job(parts, tutor_text, self._last)
        job.task = asyncio.create_task(self._run(job, after))
        self._last, self._last_job = job.task, job
        self._tasks.add(job.task)
        job.task.add_done_callback(self._tasks.discard)

    def take_back(self) -> tuple[list[AnswerPart], str] | None:
        """Withdraws the last answer handed over if its analysis has not started: Aria's
        reply was cut before the learner heard any of it, so what they say next belongs
        to the same answer. Returns its parts and the tutor text it answered."""
        job = self._last_job
        if job is None or job.started or job.task is None or job.task.done():
            return None
        job.task.cancel()
        self._last, self._last_job = job.previous, None
        return job.parts, job.tutor_text

    async def drain(self, limit_s: float) -> None:
        """Waits for pending analyses (at most `limit_s` seconds)."""
        pending = set(self._tasks)
        if pending:
            _done, late = await asyncio.wait(pending, timeout=limit_s)
            if late:
                log.warning("analysis still running at the end of the call", extra={"n": len(late)})

    async def _run(self, job: _Job, after: asyncio.Task[None] | None) -> None:
        assert self._analyzer is not None
        for task in (after, job.previous):
            if task is not None:
                await asyncio.wait({task})  # never raises, even if it was cancelled
        job.started = True
        try:
            await self._analyze(job.parts, job.tutor_text)
        except Exception:
            log.exception("answer analysis failed")

    async def _wait_for_idle(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + IDLE_MAX_WAIT_S
        while not self._conversation_idle():
            if loop.time() >= deadline:
                log.warning("conversation never idle; transcribing anyway")
                return
            await asyncio.sleep(IDLE_POLL_S)

    async def _analyze(self, parts: list[AnswerPart], tutor_text: str) -> None:
        assert self._analyzer is not None
        texts: list[str] = []
        fragments: list[Fragment] = []
        unsure: set[str] = set()
        for part in parts:
            text, words = part.text, part.words
            if part.pcm is not None and self._c.analysis_stt is not None:
                await self._wait_for_idle()
                literal = await self._c.analysis_stt.transcribe(part.pcm, VERBATIM_PROMPT)
                if literal.text.strip():
                    text, words = literal.text.strip(), literal.words
            texts.append(text)
            unsure |= {w.text for w in words if w.probability < UNSURE_BELOW}
            if part.pcm is not None:
                fragments.append(Fragment(words, part.started_at))
        answer = " ".join(texts)
        fluency = fluency_stats(fragments) if fragments else None

        analysis: Analysis | None = None
        ctx = CallContext(session_id=self._session_id, turn_idx=parts[-1].turn_idx)
        try:
            analysis = await self._analyzer.analyze(tutor_text, answer, unsure, ctx)
        except Exception as exc:  # LLMError, BudgetExceeded, network...
            log.error("analyzer failed", extra={"error": str(exc)})

        last_turn = parts[-1].turn_db_id
        errors = [
            ErrorRecord(
                session_id=self._session_id,
                turn_id=last_turn,
                area=e.area,
                skill=e.skill,
                original=e.original,
                correction=e.correction,
                explanation_es=e.explanation_es,
                severity=e.severity,
            )
            for e in (analysis.errors if analysis else [])
        ]
        well_used = [(s, a) for s, a in analysis.well_used] if analysis else []
        record = _fluency_record(fluency, last_turn, self._session_id, answer)
        await asyncio.to_thread(
            self._c.store.save_analysis,
            user_id=self._user_id,
            session_id=self._session_id,
            turn_id=last_turn,
            errors=errors,
            well_used=well_used,
            fluency=record,
            alpha=self._c.settings.skill_alpha,
            update_profile=self.update_profile,
        )
        self.answers += 1
        if errors and self.update_profile:
            # Spaced review: a skill with an error goes back to box 1.
            now = datetime.now(UTC)
            _box, due = demoted(now, self._c.settings.lesson_review_days)
            back = await asyncio.to_thread(
                self._c.store.demote_reviews, self._user_id, [e.skill for e in errors], due
            )
            if back:
                log.info("reviews back to box 1", extra={"skills": back})
        log.info(
            "answer analyzed",
            extra={"errors": len(errors), "well_used": len(well_used), "ok": analysis is not None},
        )
        with contextlib.suppress(Exception):  # the call may be over: results are stored
            await self._send(
                {
                    "type": "analysis.result",
                    "turn_ids": [p.turn_idx for p in parts],
                    "ok": analysis is not None,
                    "transcript": answer,
                    "errors": [
                        {
                            "area": e.area,
                            "skill": e.skill,
                            "original": e.original,
                            "correction": e.correction,
                            "explanation_es": e.explanation_es,
                            "severity": e.severity,
                        }
                        for e in errors
                    ],
                    "well_used": [s for s, _ in well_used],
                    "fluency": _fluency_payload(fluency),
                }
            )


def _fluency_record(
    stats: FluencyStats | None, turn_id: int, session_id: str, transcript: str
) -> FluencyRecord | None:
    if stats is None:
        return None
    return FluencyRecord(
        turn_id=turn_id,
        session_id=session_id,
        words=stats.words,
        wpm=stats.wpm,
        long_pauses=stats.long_pauses,
        avg_pause_ms=stats.avg_pause_ms,
        fillers=stats.fillers,
        fragments=stats.fragments,
        speaking_ms=stats.speaking_ms,
        transcript=transcript,
    )


def _fluency_payload(stats: FluencyStats | None) -> dict[str, Any] | None:
    if stats is None:
        return None
    return {
        "words": stats.words,
        "wpm": stats.wpm,
        "long_pauses": stats.long_pauses,
        "avg_pause_ms": stats.avg_pause_ms,
        "fillers": stats.fillers,
        "fragments": stats.fragments,
    }
