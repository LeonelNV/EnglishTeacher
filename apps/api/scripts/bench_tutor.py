"""Benchmark the tutor against one model: latency, format compliance and cost.

Runs the real Tutor (prompt, parser, history) through a short scripted
conversation and reports, per turn: time to first token, time to the first
complete sentence (what TTS waits for in phase 2), total time, number of
sentences, and how many sentences carried a valid emotion tag.

Calls are recorded in the app database, so their cost counts against LLM_BUDGET_USD.

    uv run python -m scripts.bench_tutor --model gemini-3.1-flash-lite \\
        --base-url https://generativelanguage.googleapis.com/v1beta/openai/ \
        --reasoning-effort minimal
    uv run python -m scripts.bench_tutor --model qwen3:4b-instruct --base-url http://localhost:11434/v1
    uv run python -m scripts.bench_tutor --provider bedrock --model us.amazon.nova-lite-v1:0

The run stops as soon as its spend passes --max-run-usd.
"""

import argparse
import asyncio
import re
import statistics
import sys
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any

from app.config import Settings
from app.db import Store, make_engine
from app.emotions import parse_emotion
from app.providers.llm import ChatMessage, ChatStream, LLMProvider, TokenUsage, build_provider
from app.services.llm_client import BudgetGuard, CallContext, LLMClient
from app.services.pricing import load_pricing, resolve_price
from app.services.tutor import Persona, Tutor

USER_TURNS = [
    "Hi Aria! I'm good, a little tired because I work a lot this week.",
    "I am software developer in Guadalajara. I make apps for a bank.",
    "Last weekend I goed to Chapala lake with my wife and my dog Rocky.",
    "We eated fish and we walked near the water. It was very relax.",
    "Do you have any pet? What you do in your free time?",
]
TAG_RE = re.compile(r"\[([^\[\]]{0,24})\]")


class RecordingProvider:
    """Wraps a provider to keep the raw text of the last reply (to check the tags)."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.name = inner.name
        self.is_local = inner.is_local
        self.last_raw = ""

    def stream_chat(self, messages: Sequence[ChatMessage], model: str, **opts: Any) -> ChatStream:
        inner_stream = self.inner.stream_chat(messages, model, **opts)
        outer = self

        class _Stream:
            usage = TokenUsage()

            async def __aiter__(self) -> AsyncIterator[str]:
                outer.last_raw = ""
                async for d in inner_stream:
                    outer.last_raw += d
                    yield d
                self.usage = inner_stream.usage

        return _Stream()

    async def complete_json(self, *args: Any, **kwargs: Any) -> Any:
        return await self.inner.complete_json(*args, **kwargs)


def p50(values: list[float]) -> float:
    return statistics.median(values) if values else float("nan")


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--provider", default="openai_compatible")
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", default="")
    ap.add_argument("--reasoning-effort", default="")
    ap.add_argument("--temperature", type=float, default=0.8)
    ap.add_argument("--runs", type=int, default=1, help="repeat the whole conversation")
    ap.add_argument("--max-run-usd", type=float, default=0.05, help="abort above this spend")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    settings = Settings()
    store = Store(make_engine(settings.database_url))
    budget = BudgetGuard(
        settings.llm_budget_usd, settings.llm_budget_margin_usd, store.total_llm_cost
    )
    inner = build_provider(
        args.provider,
        base_url=args.base_url,
        api_key=settings.tutor_api_key,
        aws_region=settings.aws_region,
        aws_profile=settings.aws_profile,
    )
    provider = RecordingProvider(inner)
    price = resolve_price(args.model, is_local=provider.is_local, table=load_pricing())

    def client(purpose: str) -> LLMClient:
        return LLMClient(
            purpose=purpose,
            provider=provider,
            model=args.model,
            price=price,
            budget=budget,
            record=store.add_llm_call,
            opts={
                "temperature": args.temperature,
                "max_tokens": settings.tutor_max_tokens,
                "reasoning_effort": args.reasoning_effort,
            },
        )

    spent_before = budget.spent()
    first_tokens: list[float] = []
    first_sentences: list[float] = []
    totals: list[float] = []
    tagged = sentences_total = 0
    print(f"\n{args.model} (reasoning_effort={args.reasoning_effort or 'default'})\n")
    for run in range(args.runs):
        tutor = Tutor(
            llm=client("bench_tutor"),
            summarizer=client("bench_summary"),
            persona=Persona(settings.character_name, settings.character_persona),
            history_turns=settings.history_turns,
        )
        for turn, user_text in enumerate([None, *USER_TURNS]):
            ctx = CallContext(session_id=f"bench-{run}", turn_idx=turn)
            start = time.perf_counter()
            first_sentence: float | None = None
            texts: list[str] = []
            async for sentence in tutor.respond(user_text, ctx):
                if first_sentence is None:
                    first_sentence = (time.perf_counter() - start) * 1000
                texts.append(f"[{sentence.emotion}] {sentence.text}")
            total = (time.perf_counter() - start) * 1000
            valid_tags = sum(1 for t in TAG_RE.findall(provider.last_raw) if parse_emotion(t))
            tagged += min(valid_tags, len(texts))
            sentences_total += len(texts)
            assert ctx.record is not None
            if ctx.record.first_token_ms is not None:
                first_tokens.append(ctx.record.first_token_ms)
            if first_sentence is not None:
                first_sentences.append(first_sentence)
            totals.append(total)
            print(
                f"  turn {turn}: first token {ctx.record.first_token_ms or 0:6.0f} ms | "
                f"first sentence {first_sentence or 0:6.0f} ms | total {total:6.0f} ms | "
                f"{ctx.record.output_tokens} out tok"
            )
            if user_text:
                print(f"    learner: {user_text}")
            print(f"    {settings.character_name}: {' '.join(texts)}")
            if budget.spent() - spent_before > args.max_run_usd:
                await tutor.close()
                sys.exit(f"aborted: this run spent more than ${args.max_run_usd}")
        await tutor.close()

    spent = budget.spent() - spent_before
    print(
        f"\n  p50 first token {p50(first_tokens):.0f} ms | p50 first sentence "
        f"{p50(first_sentences):.0f} ms | p50 total {p50(totals):.0f} ms\n"
        f"  emotion tags: {tagged}/{sentences_total} sentences | "
        f"cost of this run ${spent:.5f} | total recorded spend ${budget.spent():.4f}"
    )


if __name__ == "__main__":
    asyncio.run(main())
