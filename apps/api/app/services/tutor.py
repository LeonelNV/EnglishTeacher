"""The conversational tutor: builds the prompt, streams the reply as tagged sentences
and keeps the conversation memory (recent turns verbatim + a rolling summary)."""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.emotions import Emotion
from app.logging_config import turn_id_var
from app.providers.llm import ChatMessage
from app.services.lessons import Lesson
from app.services.llm_client import CallContext, LLMClient
from app.services.prompts import render_prompt
from app.services.roleplay import Scene
from app.services.scenarios import FREE_TALK_LEVEL, levels
from app.services.sentence_parser import Sentence, SentenceParser

log = logging.getLogger(__name__)

CALL_STARTED = "[The call has started.]"
CALL_CONTINUES = "[The call continues; earlier turns are summarized in your instructions.]"
# A call that was cut off (phone locked, network lost) and continued: said once, not
# kept in the history.
CALL_RESUMED = (
    "[The call was cut off for a moment and has just resumed. Welcome the learner back "
    "in a few words and pick up the conversation where you left it.]"
)
NO_PROFILE = "No data yet: this is one of the first conversations. Just get to know the learner."
# Summarize evicted turns in batches, so the background model isn't called every turn.
SUMMARY_BATCH = 4
EMPTY_REPLY_RETRIES = 1
# Gemini sometimes answers a specific conversation with nothing, every time (seen with
# "For example, I rolled... The 7 Kingdong's knife."). Asking again with this note
# appended to the learner's message got a normal reply in 8 of 8 tries.
EMPTY_REPLY_NUDGE = "(The learner is waiting for your reply. Answer them now, in character.)"
# Said when even the nudged retry is empty, so the learner is never left in silence.
FALLBACK_REPLY = Sentence(
    0, "Sorry, I lost my train of thought. Could you say that again?", Emotion.THINKING
)


@dataclass(frozen=True)
class Persona:
    name: str
    description: str


@dataclass
class HistoryEntry:
    role: Literal["user", "assistant"]
    content: str  # assistant entries keep their emotion tags, to reinforce the format


class Tutor:
    """One instance per conversation."""

    def __init__(
        self,
        *,
        llm: LLMClient,
        summarizer: LLMClient,
        persona: Persona,
        history_turns: int,
        topic: str | None = None,
        profile_summary: str | None = None,
        session_id: str | None = None,
        first_token_timeout: float = 0,
        on_summary: Callable[[str, int], Awaitable[None]] | None = None,
        scene: Scene | None = None,
        lesson: Lesson | None = None,
    ) -> None:
        """`on_summary(summary, upto)`: called after each rolling-summary update, so it
        can be stored and a resumed call keeps its memory (see `restore`).
        `scene`: a roleplay call (its prompt follows the goals as they are met);
        `lesson`: a lesson call (its prompt follows the phase); neither: free talk
        about `topic`."""
        self._llm = llm
        self._summarizer = summarizer
        self._persona = persona
        self._history_turns = max(2, history_turns)
        self._topic = topic
        self._profile_summary = profile_summary
        self._session_id = session_id
        self._first_token_timeout = first_token_timeout
        self._on_summary = on_summary
        self._scene = scene
        self._lesson = lesson
        self.history: list[HistoryEntry] = []
        self.summary = ""
        self._summarized_upto = 0  # history[:_summarized_upto] is covered by `summary`
        self._summary_task: asyncio.Task[None] | None = None

    # --- prompt -----------------------------------------------------------

    def system_prompt(self) -> str:
        if self._scene is not None:
            mode = self._scene.prompt()
            level = self._scene.level
        elif self._lesson is not None:
            mode = self._lesson.prompt()
            level = levels()[FREE_TALK_LEVEL]
        else:
            level = levels()[FREE_TALK_LEVEL]
            topic = f"The learner chose: {self._topic}." if self._topic else "Free conversation."
            mode = render_prompt("modes/free", TOPIC=topic)
        return render_prompt(
            "tutor",
            CHARACTER_NAME=self._persona.name,
            CHARACTER_PERSONA=self._persona.description,
            LEARNER_LEVEL=level.learner,
            MODE=mode.strip(),
            EMOTIONS=", ".join(e.value for e in Emotion),
            PROFILE_SUMMARY=self._profile_summary or NO_PROFILE,
            SESSION_SUMMARY=self.summary or "Nothing yet.",
        )

    def _window_start(self) -> int:
        # Turns leave the window only once the summary covers them.
        return min(self._summarized_upto, max(0, len(self.history) - self._history_turns))

    def build_messages(self) -> list[ChatMessage]:
        window = self.history[self._window_start() :]
        messages: list[ChatMessage] = [{"role": "system", "content": self.system_prompt()}]
        if not window or window[0].role == "assistant":
            # Chat APIs expect a user message first.
            messages.append(
                {"role": "user", "content": CALL_CONTINUES if self.history else CALL_STARTED}
            )
        messages.extend({"role": e.role, "content": e.content} for e in window)
        return messages

    def restore(
        self, turns: Sequence[tuple[str, str]], summary: str | None, summarized_upto: int
    ) -> None:
        """Rebuilds the memory of a call that is being continued. `turns`: its stored
        (role, text) turns in order. Stored replies have no emotion tags: each gets a
        neutral one, so the history still shows the format.

        A reply cut before the learner heard any of it is stored empty; the live
        history had kept it (blank) only if the summary already covered it, so the
        indexes the summary counts stay the same."""
        self.history = []
        for i, (role, text) in enumerate(turns):
            if role not in ("user", "assistant"):
                continue
            if not text.strip():
                if i < summarized_upto:
                    self.history.append(HistoryEntry(role, ""))  # type: ignore[arg-type]
                continue
            content = text if role == "user" else f"[{Emotion.NEUTRAL.value}] {text}"
            self.history.append(HistoryEntry(role, content))  # type: ignore[arg-type]
        self.summary = summary or ""
        self._summarized_upto = min(summarized_upto, len(self.history)) if summary else 0
        self._maybe_summarize()

    # --- turns ------------------------------------------------------------

    def add_user_message(self, text: str) -> None:
        """Records what the learner said. Several in a row are fine: the learner may keep
        talking before the tutor answers; `respond(None)` then answers all of them."""
        self.history.append(HistoryEntry("user", text))

    def trim_last_reply(self, heard: list[Sentence]) -> None:
        """Barge-in: keeps only the sentences of the latest reply that the learner heard."""
        for i in range(len(self.history) - 1, -1, -1):
            if self.history[i].role == "assistant":
                if heard:
                    self.history[i].content = " ".join(s.tagged for s in heard)
                elif i >= self._summarized_upto:
                    del self.history[i]
                else:  # already summarized: keep the indexes stable
                    self.history[i].content = ""
                return

    def _store_reply(self, delivered: list[Sentence], merge: bool) -> None:
        """Keeps what Aria said. `merge`: it continues her last entry (a reply made of
        several parts), so the history never has two replies in a row."""
        content = " ".join(s.tagged for s in delivered)
        last = self.history[-1] if self.history else None
        if merge and last is not None and last.role == "assistant" and last.content:
            last.content = f"{last.content} {content}"
        else:
            self.history.append(HistoryEntry("assistant", content))

    async def say(self, text: str, merge: bool = False) -> AsyncGenerator[Sentence]:
        """A scripted reply (a roleplay's opening line, a lesson's explanation, with
        emotion tags): streamed and stored like `respond`'s, without calling the model."""
        parser = SentenceParser()
        delivered: list[Sentence] = []
        try:
            for sentence in [*parser.feed(text), *parser.flush()]:
                delivered.append(sentence)
                yield sentence
        finally:
            if delivered:
                self._store_reply(delivered, merge)

    async def respond(
        self,
        user_text: str | None,
        ctx: CallContext | None = None,
        note: str | None = None,
        merge: bool = False,
    ) -> AsyncGenerator[Sentence]:
        """Streams the tutor's sentences. `user_text=None` answers what is already in the
        history (or produces the opening greeting when it is empty).

        Only sentences that were actually yielded are stored in the history, so a
        reply interrupted by the learner keeps just the part that was delivered.
        An empty completion (seen occasionally from hosted models) is retried once with
        EMPTY_REPLY_NUDGE, and a first attempt whose first token takes longer than
        `first_token_timeout` is retried as is (hosted models occasionally stall for
        10-20 s before answering). If nothing comes, Aria says FALLBACK_REPLY.

        `note`: an app note for this reply only (e.g. CALL_RESUMED, a roleplay twist),
        sent after the last user message and not kept in the history. `merge`: see
        `_store_reply`.
        """
        if user_text is not None:
            self.add_user_message(user_text)
        messages = self.build_messages()
        if note is not None:
            messages = _with_note(messages, note)
        delivered: list[Sentence] = []
        try:
            for attempt in range(1 + EMPTY_REPLY_RETRIES):
                parser = SentenceParser()
                stream = self._llm.stream(messages, ctx)
                if attempt == 0 and self._first_token_timeout > 0:
                    stream = _first_token_guard(stream, self._first_token_timeout)
                try:
                    async for delta in stream:
                        for sentence in parser.feed(delta):
                            delivered.append(sentence)
                            yield sentence
                except TimeoutError:
                    log.warning(
                        "slow first token; retrying",
                        extra={"timeout_s": self._first_token_timeout},
                    )
                    continue
                for sentence in parser.flush():
                    delivered.append(sentence)
                    yield sentence
                if delivered:
                    break
                log.warning("empty tutor reply", extra={"attempt": attempt + 1})
                messages = _with_nudge(messages)
            if not delivered:
                log.warning("tutor fallback reply")
                delivered.append(FALLBACK_REPLY)
                yield FALLBACK_REPLY
        finally:
            if delivered:
                self._store_reply(delivered, merge)
            self._maybe_summarize()

    # --- rolling summary ----------------------------------------------------

    def _maybe_summarize(self) -> None:
        evicted_until = len(self.history) - self._history_turns
        if evicted_until - self._summarized_upto < SUMMARY_BATCH:
            return
        if self._summary_task and not self._summary_task.done():
            return
        self._summary_task = asyncio.create_task(self._summarize(evicted_until))

    async def _summarize(self, upto: int) -> None:
        turn_id_var.set(None)  # runs in the background, not as part of the turn that started it
        entries = self.history[self._summarized_upto : upto]
        transcript = "\n".join(
            f"{'Learner' if e.role == 'user' else self._persona.name}: {e.content}" for e in entries
        )
        messages: list[ChatMessage] = [
            {
                "role": "system",
                "content": render_prompt(
                    "history_summary",
                    CHARACTER_NAME=self._persona.name,
                    SUMMARY=self.summary or "(empty)",
                ),
            },
            {"role": "user", "content": f"New part of the conversation:\n{transcript}"},
        ]
        try:
            text = await self._summarizer.complete_text(
                messages, CallContext(session_id=self._session_id)
            )
        except Exception:
            log.exception("history summary failed; will retry on a later turn")
            return
        if text.strip():
            self.summary = text.strip()
            self._summarized_upto = upto
            log.info("history summarized", extra={"upto": upto, "summary_chars": len(self.summary)})
            if self._on_summary is not None:
                try:
                    await self._on_summary(self.summary, upto)
                except Exception:
                    log.exception("could not store the history summary")

    async def wait_for_summary(self) -> None:
        if self._summary_task:
            await asyncio.gather(self._summary_task, return_exceptions=True)

    async def close(self) -> None:
        if self._summary_task and not self._summary_task.done():
            self._summary_task.cancel()
            await asyncio.gather(self._summary_task, return_exceptions=True)


async def _first_token_guard(stream: AsyncIterator[str], limit_s: float) -> AsyncIterator[str]:
    """Raises TimeoutError if the first delta takes longer than `limit_s` seconds."""
    iterator = aiter(stream)
    try:
        async with asyncio.timeout(limit_s):
            first = await anext(iterator)
    except StopAsyncIteration:
        return
    yield first
    async for delta in iterator:
        yield delta


def _with_note(messages: list[ChatMessage], note: str) -> list[ChatMessage]:
    """The same request with `note` after the last message: appended to it when it is
    the learner's (some APIs refuse two user messages in a row)."""
    last = messages[-1]
    if last["role"] != "user":
        return [*messages, {"role": "user", "content": note}]
    if note in last["content"]:
        return messages
    return [*messages[:-1], {"role": "user", "content": f"{last['content']}\n\n{note}"}]


def _with_nudge(messages: list[ChatMessage]) -> list[ChatMessage]:
    """The same request with EMPTY_REPLY_NUDGE after the learner's last message."""
    return _with_note(messages, EMPTY_REPLY_NUDGE)
