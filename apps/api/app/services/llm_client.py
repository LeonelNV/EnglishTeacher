"""LLMClient: a provider + model bound to a purpose, with cost tracking and a budget guard.

Every call is recorded (provider, model, tokens, latency, estimated cost). Before a
paid call, the guard checks total recorded spend against LLM_BUDGET_USD minus a
safety margin and refuses the call if it would cross it.
"""

import logging
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.models import LLMCall
from app.providers.llm import ChatMessage, LLMError, LLMProvider, TokenUsage
from app.services.pricing import ModelPrice, estimate_tokens

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class BudgetExceededError(LLMError):
    pass


class BudgetGuard:
    def __init__(self, limit_usd: float, margin_usd: float, spent_usd: Callable[[], float]) -> None:
        self.limit_usd = limit_usd
        self.margin_usd = margin_usd
        self._spent_usd = spent_usd

    def spent(self) -> float:
        return self._spent_usd()

    def check(self) -> None:
        spent = self.spent()
        stop_at = self.limit_usd - self.margin_usd
        if spent >= stop_at:
            raise BudgetExceededError(
                f"LLM budget reached: ${spent:.4f} spent, calls stop at ${stop_at:.2f} "
                f"(LLM_BUDGET_USD={self.limit_usd}, margin {self.margin_usd})."
            )


@dataclass
class CallContext:
    """Where a call comes from; `record` is filled in when the call finishes."""

    session_id: str | None = None
    turn_idx: int | None = None
    record: LLMCall | None = field(default=None, init=False)


class LLMClient:
    def __init__(
        self,
        *,
        purpose: str,
        provider: LLMProvider,
        model: str,
        price: ModelPrice,
        budget: BudgetGuard,
        record: Callable[[LLMCall], None],
        opts: dict[str, Any] | None = None,
    ) -> None:
        self.purpose = purpose
        self.provider = provider
        self.model = model
        self.price = price
        self._budget = budget
        self._record = record
        self._opts = opts or {}

    @property
    def is_paid(self) -> bool:
        return self.price.input_per_mtok > 0 or self.price.output_per_mtok > 0

    async def warm_up(self) -> bool:
        """Loads a local model into memory so the first turn doesn't pay for it (Ollama
        loads lazily and unloads idle models). Remote models are skipped. Not recorded."""
        if not self.provider.is_local:
            return False
        start = time.perf_counter()
        stream = self.provider.stream_chat(
            [{"role": "user", "content": "Hi"}], self.model, max_tokens=1
        )
        async for _ in stream:
            pass
        ms = round((time.perf_counter() - start) * 1000)
        log.info("local model warmed up", extra={"model": self.model, "ms": ms})
        return True

    async def stream(
        self, messages: Sequence[ChatMessage], ctx: CallContext | None = None, **opts: Any
    ) -> AsyncIterator[str]:
        ctx = ctx or CallContext()
        if self.is_paid:
            self._budget.check()
        start = time.perf_counter()
        first_token_ms: float | None = None
        received: list[str] = []
        status, error = "ok", None
        stream = self.provider.stream_chat(messages, self.model, **{**self._opts, **opts})
        try:
            async for delta in stream:
                if first_token_ms is None:
                    first_token_ms = (time.perf_counter() - start) * 1000
                received.append(delta)
                yield delta
        except GeneratorExit:
            status = "cancelled"
            raise
        except BaseException as exc:
            # CancelledError (barge-in) is a BaseException; anything else is a provider failure.
            status = "cancelled" if not isinstance(exc, Exception) else "error"
            error = None if status == "cancelled" else repr(exc)
            if status == "error":
                raise LLMError(f"{self.provider.name}/{self.model}: {exc}") from exc
            raise
        finally:
            self._finish(
                ctx, messages, "".join(received), stream.usage, start, first_token_ms, status, error
            )

    async def complete_text(
        self, messages: Sequence[ChatMessage], ctx: CallContext | None = None, **opts: Any
    ) -> str:
        return "".join([delta async for delta in self.stream(messages, ctx, **opts)])

    async def complete_json(
        self,
        messages: Sequence[ChatMessage],
        schema: type[T],
        ctx: CallContext | None = None,
        **opts: Any,
    ) -> T:
        """Structured output validated with Pydantic; one retry with the validation error."""
        ctx = ctx or CallContext()
        attempt_messages = list(messages)
        for attempt in range(2):
            if self.is_paid:
                self._budget.check()
            start = time.perf_counter()
            try:
                text, usage = await self.provider.complete_json(
                    attempt_messages, self.model, schema, **{**self._opts, **opts}
                )
            except Exception as exc:
                self._finish(
                    ctx, attempt_messages, "", TokenUsage(), start, None, "error", repr(exc)
                )
                raise LLMError(f"{self.provider.name}/{self.model}: {exc}") from exc
            try:
                result = schema.model_validate_json(text)
            except ValidationError as exc:
                self._finish(
                    ctx, attempt_messages, text, usage, start, None, "error", "invalid JSON"
                )
                if attempt == 1:
                    raise LLMError(f"invalid JSON after retry: {exc}") from exc
                attempt_messages = [
                    *messages,
                    {"role": "assistant", "content": text},
                    {
                        "role": "user",
                        "content": f"That JSON is invalid: {exc}. Reply with corrected JSON only.",
                    },
                ]
                continue
            self._finish(ctx, attempt_messages, text, usage, start, None, "ok", None)
            return result
        raise AssertionError("unreachable")

    def _finish(
        self,
        ctx: CallContext,
        messages: Sequence[ChatMessage],
        output: str,
        usage: TokenUsage,
        start: float,
        first_token_ms: float | None,
        status: str,
        error: str | None,
    ) -> None:
        estimated = usage.input_tokens is None or usage.output_tokens is None
        if estimated:
            # Stream cut short (barge-in, error) or provider without usage: estimate,
            # because partial generations are still billed.
            usage = TokenUsage(
                usage.input_tokens or estimate_tokens("".join(m["content"] for m in messages)),
                usage.output_tokens or estimate_tokens(output),
            )
        call = LLMCall(
            session_id=ctx.session_id,
            turn_idx=ctx.turn_idx,
            purpose=self.purpose,
            provider=self.provider.name,
            model=self.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            usage_estimated=estimated,
            first_token_ms=first_token_ms,
            total_ms=(time.perf_counter() - start) * 1000,
            cost_usd=self.price.cost(usage),
            status=status,
            error=error,
        )
        ctx.record = call
        try:
            self._record(call)
        except Exception:
            log.exception("failed to record LLM call")
        log.info(
            "llm call",
            extra={
                "purpose": call.purpose,
                "provider": call.provider,
                "model": call.model,
                "status": call.status,
                "input_tokens": call.input_tokens,
                "output_tokens": call.output_tokens,
                "first_token_ms": round(first_token_ms, 1) if first_token_ms else None,
                "total_ms": round(call.total_ms, 1),
                "cost_usd": round(call.cost_usd, 6),
            },
        )
