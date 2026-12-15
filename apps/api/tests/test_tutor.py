import asyncio
from collections.abc import Sequence
from typing import Any

import pytest

from app.providers.llm import ChatMessage
from app.services.tutor import (
    CALL_CONTINUES,
    CALL_RESUMED,
    CALL_STARTED,
    EMPTY_REPLY_NUDGE,
    FALLBACK_REPLY,
    SUMMARY_BATCH,
    Persona,
    Tutor,
)
from tests.fakes import FakeProvider, FakeStream, make_client

PERSONA = Persona("Aria", "a 20-year-old woman who is relaxed")


def make_tutor(
    provider: FakeProvider, summarizer: FakeProvider | None = None, history_turns: int = 4
) -> Tutor:
    llm, _ = make_client(provider)
    bg, _ = make_client(summarizer or FakeProvider(default="SUMMARY"), purpose="history_summary")
    return Tutor(llm=llm, summarizer=bg, persona=PERSONA, history_turns=history_turns)


async def collect(tutor: Tutor, text: str | None) -> list[str]:
    return [s.text async for s in tutor.respond(text)]


async def test_opening_turn_sends_call_started_and_persona() -> None:
    provider = FakeProvider(default="[happy] Hey! [curious] How's it going?")
    tutor = make_tutor(provider)
    assert await collect(tutor, None) == ["Hey!", "How's it going?"]
    system, first = provider.calls[0]
    assert "You are Aria, a 20-year-old woman who is relaxed." in system["content"]
    assert "{{" not in system["content"]
    assert first == {"role": "user", "content": CALL_STARTED}
    # History keeps the normalized tagged form.
    assert tutor.history[-1].content == "[happy] Hey! [curious] How's it going?"


async def test_history_is_sent_in_order() -> None:
    provider = FakeProvider()
    tutor = make_tutor(provider, history_turns=20)
    await collect(tutor, None)
    await collect(tutor, "I went to Cancun")
    await collect(tutor, "It was hot")
    msgs = provider.calls[-1]
    roles = [m["role"] for m in msgs]
    assert roles == ["system", "user", "assistant", "user", "assistant", "user"]
    assert msgs[3]["content"] == "I went to Cancun"
    assert msgs[-1]["content"] == "It was hot"


async def test_old_turns_are_summarized_and_leave_the_window() -> None:
    def summarize(messages: Sequence[ChatMessage]) -> str:
        assert "Learner: my dog is Rocky" in messages[-1]["content"]
        return "The learner has a dog called Rocky."

    provider = FakeProvider()
    summarizer = FakeProvider(replies=[summarize])
    tutor = make_tutor(provider, summarizer, history_turns=4)

    await collect(tutor, "my dog is Rocky")
    for i in range(SUMMARY_BATCH // 2 + 1):
        await collect(tutor, f"message {i}")
    await tutor.wait_for_summary()
    assert tutor.summary == "The learner has a dog called Rocky."

    await collect(tutor, "what is my dog's name?")
    msgs = provider.calls[-1]
    system = msgs[0]["content"]
    assert "The learner has a dog called Rocky." in system
    contents = [m["content"] for m in msgs[1:]]
    assert "my dog is Rocky" not in contents  # now only in the summary
    assert len([m for m in msgs[1:] if m["content"] != CALL_CONTINUES]) <= 4 + 1


async def test_unsummarized_turns_stay_in_the_window_if_the_summary_fails() -> None:
    def broken(_: Sequence[ChatMessage]) -> str:
        raise RuntimeError("down")

    provider = FakeProvider()
    tutor = make_tutor(provider, FakeProvider(default=broken), history_turns=4)  # type: ignore[arg-type]
    await collect(tutor, "my dog is Rocky")
    for i in range(4):
        await collect(tutor, f"message {i}")
        await tutor.wait_for_summary()
    await collect(tutor, "and?")
    assert tutor.summary == ""
    assert "my dog is Rocky" in [m["content"] for m in provider.calls[-1]]


async def test_interrupted_reply_keeps_only_delivered_sentences() -> None:
    provider = FakeProvider(
        default="[happy] One. [curious] Two? [sad] Three. [happy] Four!", chunk=2, delay=0.01
    )
    tutor = make_tutor(provider)
    two_delivered = asyncio.Event()

    async def consume() -> None:
        async for s in tutor.respond("hi"):
            if s.idx == 1:
                two_delivered.set()

    task = asyncio.create_task(consume())
    await asyncio.wait_for(two_delivered.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tutor.history[-1].role == "assistant"
    assert tutor.history[-1].content.startswith("[happy] One. [curious] Two?")
    assert "Four" not in tutor.history[-1].content


async def test_empty_reply_is_retried_once_with_a_nudge() -> None:
    provider = FakeProvider(replies=["", "[happy] Sorry, hi!"])
    tutor = make_tutor(provider)
    assert await collect(tutor, "hello") == ["Sorry, hi!"]
    first, retry = provider.calls
    assert first[-1]["content"] == "hello"
    # Same conversation, with the note appended to the learner's message (not a new one).
    assert retry[:-1] == first[:-1]
    assert retry[-1] == {"role": "user", "content": f"hello\n\n{EMPTY_REPLY_NUDGE}"}
    # The nudge is not part of the conversation memory.
    assert [e.content for e in tutor.history] == ["hello", "[happy] Sorry, hi!"]


async def test_two_empty_replies_fall_back_to_asking_again() -> None:
    provider = FakeProvider(replies=["", "   "])
    tutor = make_tutor(provider)
    assert await collect(tutor, "hello") == [FALLBACK_REPLY.text]
    assert tutor.history[-1].content == FALLBACK_REPLY.tagged
    assert FALLBACK_REPLY.emotion == "thinking"


async def test_trim_last_reply_keeps_heard_sentences_or_drops_the_turn() -> None:
    provider = FakeProvider(default="[happy] One. [curious] Two.")
    tutor = make_tutor(provider, history_turns=20)
    heard = [s async for s in tutor.respond(None)][:1]
    tutor.trim_last_reply(heard)
    assert tutor.history[-1].content == "[happy] One."

    tutor.add_user_message("Wait!")
    [s async for s in tutor.respond(None)]
    tutor.trim_last_reply([])
    assert [e.role for e in tutor.history] == ["assistant", "user"]


async def test_several_user_messages_are_answered_together() -> None:
    provider = FakeProvider()
    tutor = make_tutor(provider, history_turns=20)
    tutor.add_user_message("I went to the...")
    tutor.add_user_message("...lake.")
    await collect(tutor, None)
    assert [m["content"] for m in provider.calls[0][-2:]] == ["I went to the...", "...lake."]


class StallingOnceProvider(FakeProvider):
    """The first request stalls before its first token; later ones are fast."""

    def stream_chat(self, *args: Any, **kwargs: Any) -> FakeStream:
        self.delay = 0.3 if not self.calls else 0.0
        return super().stream_chat(*args, **kwargs)


async def test_slow_first_token_is_retried_once() -> None:
    provider = StallingOnceProvider()
    llm, recorder = make_client(provider)
    bg, _ = make_client(FakeProvider(), purpose="history_summary")
    tutor = Tutor(
        llm=llm, summarizer=bg, persona=PERSONA, history_turns=4, first_token_timeout=0.05
    )
    assert await collect(tutor, None) == ["Hi there!", "How are you?"]
    assert len(provider.calls) == 2
    assert [c.status for c in recorder.calls] == ["cancelled", "ok"]


async def test_first_token_timeout_does_not_cut_a_streaming_reply() -> None:
    provider = FakeProvider(delay=0.02)
    llm, _ = make_client(provider)
    bg, _ = make_client(FakeProvider(), purpose="history_summary")
    tutor = Tutor(llm=llm, summarizer=bg, persona=PERSONA, history_turns=4, first_token_timeout=0.2)
    # The whole reply takes longer than the timeout, but the first token is quick.
    assert await collect(tutor, None) == ["Hi there!", "How are you?"]
    assert len(provider.calls) == 1


async def test_restore_rebuilds_history_with_neutral_tags_and_keeps_summary() -> None:
    provider = FakeProvider(default="[happy] Welcome back!")
    stored: list[tuple[str, int]] = []

    async def on_summary(summary: str, upto: int) -> None:
        stored.append((summary, upto))

    llm, _ = make_client(provider)
    bg, _ = make_client(FakeProvider(default="SUMMARY"), purpose="history_summary")
    tutor = Tutor(llm=llm, summarizer=bg, persona=PERSONA, history_turns=4, on_summary=on_summary)
    turns = [
        ("assistant", "Hi! How are you?"),
        ("user", "Fine"),
        ("assistant", ""),  # cut before the learner heard it, already summarized
        ("user", "I went to Monterrey"),
        ("assistant", "Oh nice!"),
        ("assistant", ""),  # cut, not summarized: gone from the live history too
    ]
    tutor.restore(turns, "They talked about trips.", 3)
    assert [(e.role, e.content) for e in tutor.history] == [
        ("assistant", "[neutral] Hi! How are you?"),
        ("user", "Fine"),
        ("assistant", ""),
        ("user", "I went to Monterrey"),
        ("assistant", "[neutral] Oh nice!"),
    ]
    assert tutor.summary == "They talked about trips."

    assert await collect_with_note(tutor, CALL_RESUMED) == ["Welcome back!"]
    sent = provider.calls[0]
    assert "They talked about trips." in sent[0]["content"]
    assert sent[-1] == {"role": "user", "content": CALL_RESUMED}
    # The note is for this reply only.
    assert all(e.content != CALL_RESUMED for e in tutor.history)
    assert tutor.history[-1].content == "[happy] Welcome back!"


async def test_restore_without_summary_starts_summarizing_from_zero() -> None:
    tutor = make_tutor(FakeProvider())
    tutor.restore([("user", "Hello"), ("assistant", "Hi!")], None, 5)
    assert tutor.summary == "" and len(tutor.history) == 2
    assert tutor.build_messages()[1]["content"] == "Hello"


async def test_summary_updates_are_reported() -> None:
    stored: list[tuple[str, int]] = []

    async def on_summary(summary: str, upto: int) -> None:
        stored.append((summary, upto))

    llm, _ = make_client(FakeProvider(default="[happy] Ok."))
    bg, _ = make_client(FakeProvider(default="SUMMARY"), purpose="history_summary")
    tutor = Tutor(llm=llm, summarizer=bg, persona=PERSONA, history_turns=2, on_summary=on_summary)
    for i in range(SUMMARY_BATCH + 1):
        await collect(tutor, f"message {i}")
    await tutor.wait_for_summary()
    assert stored and stored[-1][0] == "SUMMARY" and stored[-1][1] == tutor._summarized_upto


async def collect_with_note(tutor: Tutor, note: str) -> list[str]:
    return [s.text async for s in tutor.respond(None, note=note)]
