"""Speech to text. `WhisperSTT` runs faster-whisper locally (PLAN_V1.md, section 3)."""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.audio import STT_SAMPLE_RATE, pcm16_to_float32

log = logging.getLogger(__name__)

# Whisper tends to invent short phrases ("Thank you.") on noise: segments that the
# model itself flags as probably not speech are dropped.
_NO_SPEECH_PROB = 0.6
_MIN_AVG_LOGPROB = -1.0


@dataclass(frozen=True)
class Word:
    text: str
    start: float
    end: float
    probability: float


@dataclass
class Transcript:
    text: str
    audio_ms: float
    words: list[Word] = field(default_factory=list)
    # Set when a second, bigger model transcribed the turn again: the first text.
    first_pass: str | None = None


class STTProvider(Protocol):
    name: str

    async def transcribe(self, pcm16: bytes, context: str = "") -> Transcript:
        """`pcm16`: mono 16 kHz little-endian. Empty text means nothing intelligible.

        `context`: what was said just before (Aria's last words, the learner's earlier
        fragments). It helps with names and topic words: "Mistborn", "cousins".
        """
        ...


# Hesitations are often unsure without meaning anything: they don't trigger a recheck.
_FILLERS = {"um", "umm", "uh", "uhh", "uhm", "hmm", "mm", "er", "erm", "ah", "eh"}


def lowest_word_probability(transcript: Transcript) -> float:
    """Confidence of the least sure real word (fillers and bare punctuation skipped)."""
    probabilities = [
        w.probability
        for w in transcript.words
        if (word := "".join(c for c in w.text.lower() if c.isalnum() or c == "'"))
        and word not in _FILLERS
    ]
    return min(probabilities, default=1.0)


class SecondOpinionSTT:
    """A fast model first; when it is unsure of a word, a bigger one transcribes again.

    small.en mishears names and Spanish words ("Jaguares" -> "Juarez") and then is
    usually unsure of them. Measured on the learner's calls (docs/bitacora.md): below
    0.4, 27 % of the turns are redone (+1.3 s each) and 2 of 3 of those errors are fixed.
    """

    def __init__(self, first: STTProvider, second: STTProvider, below: float) -> None:
        self._first = first
        self._second = second
        self._below = below
        self.name = f"{first.name}+second-opinion"

    async def transcribe(self, pcm16: bytes, context: str = "") -> Transcript:
        first = await self._first.transcribe(pcm16, context)
        lowest = lowest_word_probability(first)
        if lowest >= self._below:
            return first
        second = await self._second.transcribe(pcm16, context)
        log.info("stt second opinion", extra={"lowest": round(lowest, 3)})
        second.first_pass = first.text
        return second


class WhisperSTT:
    name = "faster-whisper"

    def __init__(self, model: str, device: str, compute_type: str, beam_size: int = 1) -> None:
        # Importing torch first loads the CUDA libraries it ships (cuBLAS, cuDNN), which
        # ctranslate2 needs too: without it Windows fails with "cublas64_12.dll not found".
        import torch  # noqa: F401
        from faster_whisper import WhisperModel  # heavy imports: only with the speech group

        start = time.perf_counter()
        self._model: Any = WhisperModel(model, device=device, compute_type=compute_type)
        # One transcription at a time: the GPU is shared with TTS (and maybe the LLM).
        self._lock = asyncio.Lock()
        self._beam_size = beam_size
        self.label = f"{model}/{device}/{compute_type}"
        log.info(
            "stt loaded",
            extra={"model": self.label, "ms": round((time.perf_counter() - start) * 1000)},
        )

    def warm_up(self) -> None:
        self.transcribe_sync(bytes(STT_SAMPLE_RATE))  # 0.5 s of silence

    async def transcribe(self, pcm16: bytes, context: str = "") -> Transcript:
        async with self._lock:
            return await asyncio.to_thread(self.transcribe_sync, pcm16, context)

    def transcribe_sync(self, pcm16: bytes, context: str = "") -> Transcript:
        samples = pcm16_to_float32(pcm16)
        segments, _info = self._model.transcribe(
            samples,
            language="en",
            beam_size=self._beam_size,
            word_timestamps=True,
            condition_on_previous_text=False,
            vad_filter=False,  # the browser already cut the turn with its own VAD
            initial_prompt=context or None,
        )
        texts: list[str] = []
        words: list[Word] = []
        for seg in segments:
            if seg.no_speech_prob > _NO_SPEECH_PROB and seg.avg_logprob < _MIN_AVG_LOGPROB:
                log.info("dropped non-speech segment", extra={"text": seg.text})
                continue
            texts.append(seg.text.strip())
            words.extend(
                Word(w.word.strip(), w.start, w.end, w.probability) for w in seg.words or []
            )
        return Transcript(
            text=" ".join(t for t in texts if t),
            audio_ms=len(samples) / STT_SAMPLE_RATE * 1000,
            words=words,
        )
