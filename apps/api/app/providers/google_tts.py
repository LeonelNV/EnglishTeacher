"""Google Cloud Text-to-Speech (Chirp 3: HD voices) over its REST API with an API key."""

import asyncio
import base64
import io
import wave
from typing import Any

import httpx
import numpy as np

from app.audio import TTS_SAMPLE_RATE, float32_to_pcm16, pcm16_to_float32

URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
# Chirp is ~3 dB louder than Kokoro: same loudness, so the backup voice doesn't jump.
GAIN = 0.7
# What the API accepts as speakingRate.
MIN_RATE, MAX_RATE = 0.25, 2.0


class GoogleTTSError(RuntimeError):
    pass


class GoogleTTS:
    name = "google"
    sample_rate = TTS_SAMPLE_RATE
    parallel = True

    def __init__(
        self,
        api_key: str,
        voice: str,
        speed: float,
        timeout_s: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.voice = voice
        self._speed = speed
        self._timeout_s = timeout_s
        # A new connection costs ~0.3 s: keep it open between Aria's turns.
        self._http = httpx.AsyncClient(
            headers={"X-Goog-Api-Key": api_key},
            timeout=timeout_s,
            limits=httpx.Limits(keepalive_expiry=200),
            transport=transport,
        )

    async def synthesize(self, text: str, speed: float = 1.0) -> bytes:
        config: dict[str, Any] = {
            "audioEncoding": "LINEAR16",
            "sampleRateHertz": self.sample_rate,
        }
        rate = min(MAX_RATE, max(MIN_RATE, self._speed * speed))
        if rate != 1.0:
            config["speakingRate"] = rate
        body = {
            "input": {"text": text},
            # "en-US-Chirp3-HD-Leda" -> "en-US"
            "voice": {"languageCode": "-".join(self.voice.split("-")[:2]), "name": self.voice},
            "audioConfig": config,
        }
        async with asyncio.timeout(self._timeout_s):  # the whole request, retry included
            try:
                response = await self._http.post(URL, json=body)
            except httpx.TimeoutException:
                raise
            except httpx.TransportError:  # an idle connection the server had closed
                response = await self._http.post(URL, json=body)
        if response.status_code != 200:
            raise GoogleTTSError(f"HTTP {response.status_code}: {response.text[:300]}")
        return _pcm(base64.b64decode(response.json()["audioContent"]), self.sample_rate)


def _pcm(wav: bytes, sample_rate: int) -> bytes:
    """The samples of the WAV file the API sends."""
    with wave.open(io.BytesIO(wav)) as audio:
        shape = (audio.getframerate(), audio.getnchannels(), audio.getsampwidth())
        if shape != (sample_rate, 1, 2):
            raise GoogleTTSError(f"unexpected audio format: {shape}")
        pcm = audio.readframes(audio.getnframes())
    return float32_to_pcm16((pcm16_to_float32(pcm) * GAIN).astype(np.float32))
