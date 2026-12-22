"""Text to speech. `KokoroTTS` runs Kokoro-82M locally (PLAN_V1.md, section 3)."""

import asyncio
import logging
import time
from typing import Any, Protocol

import numpy as np

from app.audio import TTS_SAMPLE_RATE, float32_to_pcm16

log = logging.getLogger(__name__)


class TTSProvider(Protocol):
    name: str
    sample_rate: int

    async def synthesize(self, text: str, speed: float = 1.0) -> bytes:
        """Returns PCM16 little-endian mono at `sample_rate`. `speed`: relative to the
        provider's own speed (TTS_SPEED)."""
        ...


class KokoroTTS:
    name = "kokoro"
    sample_rate = TTS_SAMPLE_RATE

    def __init__(self, voice: str, speed: float, device: str) -> None:
        from kokoro import KPipeline  # heavy import: only with the speech group

        start = time.perf_counter()
        # lang_code "a" = American English; it must match the voice prefix (af_, am_).
        self._pipeline: Any = KPipeline(
            lang_code=voice[0], repo_id="hexgrad/Kokoro-82M", device=device
        )
        self._voice = voice
        self._speed = speed
        self._lock = asyncio.Lock()
        log.info(
            "tts loaded",
            extra={"voice": voice, "ms": round((time.perf_counter() - start) * 1000)},
        )

    def warm_up(self) -> None:
        self._synthesize_sync("Hi.")

    async def synthesize(self, text: str, speed: float = 1.0) -> bytes:
        async with self._lock:
            return await asyncio.to_thread(self._synthesize_sync, text, speed)

    def _synthesize_sync(self, text: str, speed: float = 1.0) -> bytes:
        chunks = [
            result.audio.detach().cpu().numpy()
            for result in self._pipeline(text, voice=self._voice, speed=self._speed * speed)
            if result.audio is not None
        ]
        if not chunks:
            return b""
        return float32_to_pcm16(np.concatenate(chunks).astype(np.float32))
