"""Drive a 10-turn conversation through the running API, like the web client would.

Turn 1 gives facts (dog and sister names); turn 10 asks for them back. By then
those turns have left the HISTORY_TURNS window, so a correct answer shows that
both the history and the rolling summary work.

    uv run uvicorn app.main:app            # in another terminal
    uv run python -m scripts.ws_conversation [--url ws://localhost:8000/ws/session]
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
import urllib.request
from typing import Any

import websockets

USER_TURNS = [
    "Hi! My name is Leo. I have a dog called Rocky and my sister's name is Valeria.",
    "I live in Guadalajara. I work like a software developer.",
    "Yesterday I have a meeting very long with my boss.",
    "After work I goed to the gym, but I was very tired.",
    "On the weekend I want to visit Valeria in Monterrey.",
    "We maybe go to a restaurant or to the mountains.",
    "I don't know, she prefer the city and I prefer nature.",
    "What do you think is better for a weekend?",
    "Ok, thank you for the advice! I need to practice more my English.",
    "Before I go: do you remember my dog's name and my sister's name?",
]


def fetch_json(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url) as resp:
        data: dict[str, Any] = json.load(resp)
        return data


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://localhost:8000/ws/session")
    ap.add_argument("--topic", default="my week and weekend plans")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    first_sentence_ms: list[float] = []
    async with websockets.connect(args.url) as ws:

        async def recv() -> dict[str, Any]:
            # Fail loudly instead of hanging (e.g. when talking to the wrong server).
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=60)
                if isinstance(raw, str):  # skip the tutor's audio frames
                    data: dict[str, Any] = json.loads(raw)
                    return data

        ready = await recv()
        print(f"session {ready['session_id']}\n")

        async def run_turn(label: str) -> None:
            start = time.perf_counter()
            first: float | None = None
            parts: list[str] = []
            while True:
                msg = await recv()
                if msg["type"] == "tutor.sentence":
                    if first is None:
                        first = (time.perf_counter() - start) * 1000
                    parts.append(f"[{msg['emotion']}] {msg['text']}")
                elif msg["type"] == "error":
                    parts.append(f"<ERROR: {msg['message']}>")
                elif msg["type"] == "tutor.turn_end":
                    break
            if first is not None:
                first_sentence_ms.append(first)
            total = (time.perf_counter() - start) * 1000
            print(f"  Aria ({label}, first sentence {first or 0:.0f} ms, total {total:.0f} ms):")
            print(f"    {' '.join(parts)}\n")

        # A benchmark run: analyzed, but it never changes the learner's profile.
        await ws.send(json.dumps({"type": "session.start", "topic": args.topic, "test": True}))
        await run_turn("opening")
        for i, text in enumerate(USER_TURNS, start=1):
            print(f"  Learner ({i}): {text}")
            await ws.send(json.dumps({"type": "user.text", "text": text}))
            echoed = await recv()
            assert echoed["type"] == "transcript.user", echoed
            await run_turn(f"turn {i}")
        await ws.send(json.dumps({"type": "session.end"}))

    http = args.url.replace("ws://", "http://").replace("wss://", "https://")
    budget_url = http.rsplit("/ws/", 1)[0] + "/api/budget"
    budget = await asyncio.to_thread(fetch_json, budget_url)
    print(
        f"p50 first sentence {statistics.median(first_sentence_ms):.0f} ms over "
        f"{len(first_sentence_ms)} turns | recorded spend ${budget['spent_usd']:.4f} "
        f"of ${budget['limit_usd']:.2f}"
    )


if __name__ == "__main__":
    asyncio.run(main())
