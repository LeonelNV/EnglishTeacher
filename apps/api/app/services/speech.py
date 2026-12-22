"""How Aria's sentences become audio: pauses between sentences, and quotes said apart.

Kokoro reads everything in the same flat voice, so when Aria quotes the learner ("In
one of our calls you said "I go yesterday"...") it sounded as if she said it herself.
Text in quotes is synthesized on its own, slower, with a short silence around it, and
every sentence after a reply's first starts with a pause, so a beginner can follow.
"""

import re
from dataclasses import dataclass

from app.providers.tts import TTSProvider

# "double", “curly” or 'single' quotes. A single quote counts only with no letter
# outside it, so apostrophes (don't, Aria's) are left alone.
_QUOTE = re.compile(r"\"([^\"]+)\"|“([^”]+)”|(?<![\w'])'([^']+)'(?![\w'])")
_HAS_WORD = re.compile(r"[A-Za-z0-9]")


@dataclass(frozen=True)
class Part:
    text: str
    quote: bool


@dataclass(frozen=True)
class Voice:
    """How one call sounds. Speeds are relative to TTS_SPEED."""

    speed: float = 1.0
    # Silence before each sentence of a reply but the first (none before the first:
    # it would only add latency).
    pause_ms: int = 0
    # Quoted text, relative to `speed`, and the silence around it.
    quote_speed: float = 0.85
    quote_pause_ms: int = 250


def spoken_parts(text: str) -> list[Part]:
    """The sentence split into plain text and quotes, in order. Parts without a word
    (the "." after a quote) are dropped."""
    parts: list[Part] = []
    pos = 0
    for match in _QUOTE.finditer(text):
        _add(parts, text[pos : match.start()], quote=False)
        _add(parts, next(g for g in match.groups() if g is not None), quote=True)
        pos = match.end()
    _add(parts, text[pos:], quote=False)
    return parts


def _add(parts: list[Part], text: str, quote: bool) -> None:
    text = text.strip() if quote else text.strip().lstrip(",;: ")
    if _HAS_WORD.search(text):
        parts.append(Part(text, quote))


def silence(ms: int, sample_rate: int) -> bytes:
    """PCM16 mono silence."""
    return bytes(2 * round(sample_rate * max(ms, 0) / 1000))


async def synthesize_sentence(tts: TTSProvider, text: str, voice: Voice, first: bool) -> bytes:
    """One sentence as PCM16: quotes apart and slower, and a pause before it unless it
    opens the reply."""
    parts = spoken_parts(text)
    if not any(p.quote for p in parts):
        pcm = await tts.synthesize(text, voice.speed)
    else:
        chunks: list[bytes] = []
        for i, part in enumerate(parts):
            if i > 0 and (part.quote or parts[i - 1].quote):
                chunks.append(silence(voice.quote_pause_ms, tts.sample_rate))
            speed = voice.speed * (voice.quote_speed if part.quote else 1.0)
            chunks.append(await tts.synthesize(part.text, speed))
        pcm = b"".join(chunks)
    if pcm and not first and voice.pause_ms > 0:
        pcm = silence(voice.pause_ms, tts.sample_rate) + pcm
    return pcm
