"""Fluency of one learner answer, from Whisper's word timestamps (PLAN_V1.md, section 9).

An answer can arrive in several fragments (the learner paused long enough for the
VAD to end the turn): the gap between two fragments counts as a pause too.
"""

import itertools
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.providers.stt import Word

LONG_PAUSE_S = 0.5
FILLERS = frozenset({"um", "umm", "uh", "uhh", "uhm", "er", "erm", "eh", "ah", "hmm", "mm", "este"})
_LETTERS = re.compile(r"[a-z']+")


@dataclass(frozen=True)
class Fragment:
    """One piece of the answer: its words (times relative to the fragment's audio) and
    when that audio started, in seconds on a common clock."""

    words: Sequence[Word]
    started_at: float


@dataclass(frozen=True)
class FluencyStats:
    words: int
    wpm: float | None
    long_pauses: int
    avg_pause_ms: float | None
    fillers: int
    fragments: int
    speaking_ms: float


def _clean(word: str) -> str:
    match = _LETTERS.search(word.lower().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'"))
    return match.group(0) if match else ""


def count_fillers(words: Sequence[str]) -> int:
    """um/uh/eh…, "you know", and "like" used as a filler (set off by commas, which is
    how Whisper writes it: "there is not, like, um, a lot")."""
    count = 0
    for i, raw in enumerate(words):
        word = _clean(raw)
        if word in FILLERS:
            count += 1
        elif word == "like":
            before = words[i - 1] if i > 0 else ""
            if raw.rstrip().endswith(",") or before.rstrip().endswith(","):
                count += 1
        elif word == "know" and i > 0 and _clean(words[i - 1]) == "you":
            after = raw.rstrip()
            if after.endswith((",", "?", ".")) or i == len(words) - 1:
                count += 1
    return count


def fluency_stats(fragments: Sequence[Fragment]) -> FluencyStats:
    timeline = [
        (f.started_at + w.start, f.started_at + w.end, w.text)
        for f in fragments
        for w in f.words
        if _clean(w.text)
    ]
    timeline.sort()
    texts = [t for _, _, t in timeline]
    fillers = count_fillers(texts)
    words = len(texts) - fillers
    if not timeline:
        return FluencyStats(0, None, 0, None, 0, len(fragments), 0.0)
    pauses = [
        nxt_start - end
        for (_, end, _), (nxt_start, _, _) in itertools.pairwise(timeline)
        if nxt_start - end > LONG_PAUSE_S
    ]
    total_s = timeline[-1][1] - timeline[0][0]
    speaking_s = max(total_s - sum(pauses), 0.0)
    return FluencyStats(
        words=words,
        wpm=round(words / speaking_s * 60, 1) if speaking_s >= 1 else None,
        long_pauses=len(pauses),
        avg_pause_ms=round(sum(pauses) / len(pauses) * 1000) if pauses else None,
        fillers=fillers,
        fragments=len(fragments),
        speaking_ms=round(speaking_s * 1000),
    )
