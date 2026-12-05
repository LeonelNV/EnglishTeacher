"""Fake LLM provider with scripted replies, used instead of a real SDK in tests."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from app.config import Settings
from app.models import LLMCall
from app.providers.llm import ChatMessage, TokenUsage
from app.services.llm_client import BudgetGuard, LLMClient
from app.services.pricing import FREE, ModelPrice

T = TypeVar("T", bound=BaseModel)
Reply = str | Callable[[Sequence[ChatMessage]], str]


class FakeStream:
    def __init__(
        self, text: str, chunk: int, delay: float, fail_after: int | None, report_usage: bool
    ) -> None:
        self._text = text
        self._chunk = chunk
        self._delay = delay
        self._fail_after = fail_after
        self._report_usage = report_usage
        self.usage = TokenUsage()

    async def __aiter__(self) -> AsyncIterator[str]:
        pieces = [self._text[i : i + self._chunk] for i in range(0, len(self._text), self._chunk)]
        for i, piece in enumerate(pieces):
            if self._fail_after is not None and i == self._fail_after:
                raise RuntimeError("provider exploded")
            if self._delay:
                await asyncio.sleep(self._delay)
            yield piece
        if self._report_usage:
            self.usage = TokenUsage(input_tokens=1000, output_tokens=100)


class FakeProvider:
    name = "fake"

    def __init__(
        self,
        replies: list[Reply] | None = None,
        *,
        default: Reply = "[happy] Hi there! [curious] How are you?",
        is_local: bool = False,
        chunk: int = 3,
        delay: float = 0.0,
        fail_after: int | None = None,
        report_usage: bool = True,
        json_replies: list[str] | None = None,
    ) -> None:
        self.replies = list(replies or [])
        self.default = default
        self.is_local = is_local
        self.chunk = chunk
        self.delay = delay
        self.fail_after = fail_after
        self.report_usage = report_usage
        self.json_replies = list(json_replies or [])
        self.calls: list[list[ChatMessage]] = []
        self.opts: list[dict[str, Any]] = []

    def stream_chat(self, messages: Sequence[ChatMessage], model: str, **opts: Any) -> FakeStream:
        self.calls.append(list(messages))
        self.opts.append(opts)
        reply = self.replies.pop(0) if self.replies else self.default
        text = reply(messages) if callable(reply) else reply
        return FakeStream(text, self.chunk, self.delay, self.fail_after, self.report_usage)

    async def complete_json(
        self, messages: Sequence[ChatMessage], model: str, schema: type[T], **opts: Any
    ) -> tuple[str, TokenUsage]:
        self.calls.append(list(messages))
        return self.json_replies.pop(0), TokenUsage(500, 50)


class Recorder:
    def __init__(self) -> None:
        self.calls: list[LLMCall] = []

    def __call__(self, call: LLMCall) -> None:
        self.calls.append(call)

    def total(self) -> float:
        return sum(c.cost_usd for c in self.calls)


PAID = ModelPrice(input_per_mtok=1.0, output_per_mtok=10.0)


def make_client(
    provider: FakeProvider,
    *,
    price: ModelPrice | None = None,
    budget_usd: float = 5.0,
    margin_usd: float = 0.5,
    purpose: str = "tutor",
) -> tuple[LLMClient, Recorder]:
    recorder = Recorder()
    price = price if price is not None else (FREE if provider.is_local else PAID)
    client = LLMClient(
        purpose=purpose,
        provider=provider,
        model="fake-model",
        price=price,
        budget=BudgetGuard(budget_usd, margin_usd, recorder.total),
        record=recorder,
    )
    return client, recorder


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "tutor_model": "gemini-3.1-flash-lite",
        "analyzer_model": "gemini-3.1-flash-lite",
        "database_url": f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]
