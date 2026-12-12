"""Voice conversation benchmark: the same 10 learner turns as ws_conversation, spoken.

The learner's voice is synthesized once with Kokoro (a male voice, so it differs
from Aria) and cached in data/voice_bench/. Each turn is sent like the browser
does (speech_start, PCM16 16 kHz, speech_end) to the running API. Per-stage
latencies come from the TurnMetrics the server stores; the script also reports
what it saw on the wire and, on one turn, interrupts the tutor (barge-in) to
measure how fast the server stops.

By default the next turn is sent as soon as a reply ends: the worst case for the
server. `--pace` waits like a real call (Aria's audio plays, then the learner talks
for as long as their clip lasts), which leaves room for background work such as the
phase 4 analysis.

Needs the speech group:  uv sync --group speech
    uv run uvicorn app.main:app --port 8001          # another terminal
    uv run python -m scripts.voice_bench --url ws://localhost:8001/ws/session
"""

import argparse
import asyncio
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import websockets

from app.audio import (
    STT_SAMPLE_RATE,
    TTS_SAMPLE_RATE,
    float32_to_pcm16,
    resample,
    unpack_audio_frame,
)
from app.config import Settings
from app.db import Store, make_engine
from scripts.ws_conversation import USER_TURNS

CACHE = Path(__file__).resolve().parent.parent / "data" / "voice_bench"
LEARNER_VOICE = "am_adam"
BARGE_IN_TURN = 7  # 1-based learner turn whose reply gets interrupted


def learner_audio(texts: list[str]) -> list[bytes]:
    CACHE.mkdir(parents=True, exist_ok=True)
    paths = [
        CACHE / f"{hashlib.sha1(f'{LEARNER_VOICE}:{t}'.encode()).hexdigest()[:12]}.pcm"
        for t in texts
    ]
    if not all(p.exists() for p in paths):
        import numpy as np
        from kokoro import KPipeline

        pipeline = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M", device="cuda")
        for text, path in zip(texts, paths, strict=True):
            chunks = [r.audio.cpu().numpy() for r in pipeline(text, voice=LEARNER_VOICE)]
            samples = resample(np.concatenate(chunks), TTS_SAMPLE_RATE, STT_SAMPLE_RATE)
            path.write_bytes(float32_to_pcm16(samples))
    return [p.read_bytes() for p in paths]


def pct(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1]


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--url", default="ws://localhost:8000/ws/session")
    ap.add_argument("--topic", default="my week and weekend plans")
    ap.add_argument("--pace", action="store_true", help="wait for playback and speaking time")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    audios = learner_audio(USER_TURNS)
    wire_first_audio: list[float] = []
    barge_in_ms: float | None = None

    async with websockets.connect(args.url, max_size=None) as ws:

        async def recv() -> tuple[str, Any]:
            data = await asyncio.wait_for(ws.recv(), timeout=60)
            if isinstance(data, bytes):
                return "audio", data
            return "json", json.loads(data)

        ready = (await recv())[1]
        session_id = ready["session_id"]
        print(f"session {session_id} | audio {ready['audio']}\n")

        async def run_reply(sent_at: float, label: str, barge_in: bool = False) -> float:
            """Returns how long Aria's audio would still play after the reply ends (s)."""
            nonlocal barge_in_ms
            first_audio: float | None = None
            audio_s = 0.0
            parts: list[str] = []
            interrupted_at: float | None = None
            while True:
                kind, msg = await recv()
                if kind == "audio":
                    audio_s += len(unpack_audio_frame(msg)[2]) / 2 / TTS_SAMPLE_RATE
                    if first_audio is None:
                        first_audio = (time.perf_counter() - sent_at) * 1000
                        if barge_in:
                            turn_id = int.from_bytes(msg[:4], "little")
                            interrupted_at = time.perf_counter()
                            await ws.send(
                                json.dumps(
                                    {
                                        "type": "user.speech_start",
                                        "turn_id": turn_id,
                                        "played_idx": 0,
                                    }
                                )
                            )
                    continue
                if msg["type"] == "transcript.user":
                    print(f"    heard: {msg['text']!r}")
                elif msg["type"] == "tutor.sentence":
                    parts.append(f"[{msg['emotion']}] {msg['text']}")
                elif msg["type"] == "error":
                    parts.append(f"<ERROR: {msg['message']}>")
                elif msg["type"] == "tutor.turn_end":
                    break
            if interrupted_at is not None:
                barge_in_ms = (time.perf_counter() - interrupted_at) * 1000
            if first_audio is not None and label != "opening":
                wire_first_audio.append(first_audio)
            flag = "  (interrupted after the 1st sentence)" if barge_in else ""
            print(f"  Aria ({label}, first audio {first_audio or 0:.0f} ms){flag}:")
            print(f"    {' '.join(parts)}\n")
            if first_audio is None or interrupted_at is not None:
                return 0.0
            return max(0.0, sent_at + first_audio / 1000 + audio_s - time.perf_counter())

        # A benchmark run: analyzed, but it never changes the learner's profile.
        await ws.send(json.dumps({"type": "session.start", "topic": args.topic, "test": True}))
        playing = await run_reply(time.perf_counter(), "opening")
        for i, (text, pcm) in enumerate(zip(USER_TURNS, audios, strict=True), start=1):
            print(f"  Learner ({i}, {len(pcm) / 2 / STT_SAMPLE_RATE:.1f} s): {text}")
            barge_in = i == BARGE_IN_TURN
            if args.pace:
                await asyncio.sleep(playing)  # the learner listens to Aria
            await ws.send(json.dumps({"type": "user.speech_start"}))
            if args.pace:
                await asyncio.sleep(len(pcm) / 2 / STT_SAMPLE_RATE)  # and talks
            await ws.send(pcm)
            await ws.send(json.dumps({"type": "user.speech_end", "client_ts": time.time()}))
            playing = await run_reply(time.perf_counter(), f"turn {i}", barge_in)
        await ws.send(json.dumps({"type": "session.end"}))

    store = Store(make_engine(Settings().database_url))
    rows = [
        store.turn_metrics(t.id or 0)
        for t in store.turns(session_id)
        if t.role == "assistant" and t.idx > 0
    ]
    metrics = [m for m in rows if m is not None and m.stt_ms is not None]
    print("Per stage over the learner turns (server side, ms):")
    for name in (
        "stt_ms",
        "llm_first_token_ms",
        "llm_first_sentence_ms",
        "tts_first_audio_ms",
        "end_to_first_audio_ms",
    ):
        values = [v for m in metrics if (v := getattr(m, name)) is not None]
        print(f"  {name:24s} p50 {pct(values, 50):6.0f} | p95 {pct(values, 95):6.0f}")
    print(
        f"  wire: speech_end sent -> first audio frame received  p50 "
        f"{pct(wire_first_audio, 50):.0f} | p95 {pct(wire_first_audio, 95):.0f}"
    )
    if barge_in_ms is not None:
        print(f"  barge-in: speech_start sent -> tutor.turn_end received {barge_in_ms:.0f} ms")


if __name__ == "__main__":
    asyncio.run(main())
