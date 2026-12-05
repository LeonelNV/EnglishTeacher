import asyncio

import pytest
from pydantic import BaseModel

from app.providers.llm import LLMError
from app.services.llm_client import BudgetExceededError, CallContext
from tests.fakes import FakeProvider, make_client


async def test_stream_records_usage_latency_and_cost() -> None:
    client, rec = make_client(FakeProvider(default="[happy] Hello!"))
    ctx = CallContext(session_id="s1", turn_idx=3)
    text = "".join([d async for d in client.stream([{"role": "user", "content": "hi"}], ctx)])
    assert text == "[happy] Hello!"
    [call] = rec.calls
    assert ctx.record is call
    assert (call.session_id, call.turn_idx, call.purpose, call.status) == ("s1", 3, "tutor", "ok")
    assert (call.input_tokens, call.output_tokens, call.usage_estimated) == (1000, 100, False)
    # 1000 in * $1/M + 100 out * $10/M
    assert call.cost_usd == pytest.approx(0.002)
    assert call.first_token_ms is not None and call.total_ms >= call.first_token_ms


async def test_budget_guard_blocks_paid_calls_near_the_limit() -> None:
    client, rec = make_client(FakeProvider(), budget_usd=0.0035, margin_usd=0.001)
    await client.complete_text([{"role": "user", "content": "hi"}])  # spent 0.002 < 0.0025
    await client.complete_text([{"role": "user", "content": "hi"}])  # spent 0.004 now
    with pytest.raises(BudgetExceededError):
        await client.complete_text([{"role": "user", "content": "hi"}])
    assert len(rec.calls) == 2


async def test_local_models_are_free_and_never_blocked() -> None:
    client, rec = make_client(FakeProvider(is_local=True), budget_usd=0.0)
    await client.complete_text([{"role": "user", "content": "hi"}])
    assert rec.calls[0].cost_usd == 0.0


async def test_cancelled_stream_is_recorded_with_estimated_tokens() -> None:
    provider = FakeProvider(default="x" * 400, chunk=4, delay=0.01)
    client, rec = make_client(provider)

    async def consume() -> None:
        async for _ in client.stream([{"role": "user", "content": "y" * 400}]):
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    [call] = rec.calls
    assert call.status == "cancelled"
    assert call.usage_estimated
    assert call.input_tokens == 100  # 400 chars / 4
    assert 0 < (call.output_tokens or 0) < 100
    assert call.cost_usd > 0  # partial generations are billed too


async def test_provider_failure_is_wrapped_and_recorded() -> None:
    client, rec = make_client(FakeProvider(fail_after=1))
    with pytest.raises(LLMError, match="provider exploded"):
        await client.complete_text([{"role": "user", "content": "hi"}])
    assert rec.calls[0].status == "error"


class Verdict(BaseModel):
    ok: bool
    reason: str


async def test_complete_json_retries_once_on_invalid_json() -> None:
    provider = FakeProvider(json_replies=['{"ok": true}', '{"ok": true, "reason": "fine"}'])
    client, rec = make_client(provider)
    result = await client.complete_json([{"role": "user", "content": "judge"}], Verdict)
    assert result == Verdict(ok=True, reason="fine")
    assert [c.status for c in rec.calls] == ["error", "ok"]
    # The retry shows the model its invalid answer and the validation error.
    retry = provider.calls[1]
    assert retry[-2] == {"role": "assistant", "content": '{"ok": true}'}
    assert "invalid" in retry[-1]["content"]


async def test_complete_json_gives_up_after_the_retry() -> None:
    client, _ = make_client(FakeProvider(json_replies=["nope", "still nope"]))
    with pytest.raises(LLMError, match="invalid JSON after retry"):
        await client.complete_json([{"role": "user", "content": "judge"}], Verdict)
