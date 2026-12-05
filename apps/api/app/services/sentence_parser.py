"""Streaming parser: turns LLM text deltas into sentences tagged with an emotion.

The tutor writes `[happy] That sounds amazing! [curious] What did you do there?`.
Each complete sentence is emitted as soon as it is known to be complete, so TTS
can start on it while the LLM is still generating the next one.

Rules (PLAN_V1.md, section 7):
- A sentence ends at `.`, `?`, `!` or `…` followed by whitespace or by a new tag,
  except after common abbreviations (Mr., Dr., e.g., ...). Decimals like 3.5 are
  not boundaries because no space follows the dot.
- A tag at the start of a sentence sets its emotion. A tag in the middle of the
  text also starts a new sentence.
- Missing or invalid tags fall back to `neutral`.
"""

import logging
import re
from dataclasses import dataclass

from app.emotions import Emotion, parse_emotion

log = logging.getLogger(__name__)

_MAX_TAG_LEN = 24
_TAG_RE = re.compile(rf"\[([^\[\]\n]{{0,{_MAX_TAG_LEN}}})\]")
_END_PUNCT = ".?!…"  # incl. the ellipsis character
_CLOSERS = "\"')]”’"  # noqa: RUF001 (curly closing quotes are intended)
_ABBREVIATIONS = frozenset(
    {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "e.g", "i.e", "a.m", "p.m", "u.s"}
)
_MARKDOWN_RE = re.compile(r"[*_#`]+")
# Emoji and pictographs: the text is read aloud, so they are dropped.
_EMOJI_RE = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f\u200d]+")
_SPACES_RE = re.compile(r"\s+")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([.,?!…])")


@dataclass(frozen=True)
class Sentence:
    idx: int
    text: str
    emotion: Emotion

    @property
    def tagged(self) -> str:
        """Normalized form used in the conversation history sent back to the LLM."""
        return f"[{self.emotion}] {self.text}"


class SentenceParser:
    def __init__(self) -> None:
        self._buf = ""
        self._emotion: Emotion | None = None
        self._next_idx = 0

    def feed(self, delta: str) -> list[Sentence]:
        self._buf += delta
        return self._drain(final=False)

    def flush(self) -> list[Sentence]:
        """Call when the stream ends: emits whatever is left as a last sentence."""
        return self._drain(final=True)

    def _drain(self, final: bool) -> list[Sentence]:
        out: list[Sentence] = []
        while True:
            self._buf = self._buf.lstrip()
            if not self._buf:
                break
            if self._buf.startswith("["):
                tag = _TAG_RE.match(self._buf)
                if tag:
                    self._set_emotion(tag.group(1))
                    self._buf = self._buf[tag.end() :]
                    continue
                if not final and self._could_be_tag(0):
                    break  # wait for the rest of the tag
            end = self._find_boundary(final)
            if end is None:
                break
            text, self._buf = self._buf[:end], self._buf[end:]
            sentence = self._emit(text)
            if sentence:
                out.append(sentence)
        return out

    def _find_boundary(self, final: bool) -> int | None:
        s = self._buf
        n = len(s)
        for j in range(1, n):
            c = s[j]
            if c == "[":
                if _TAG_RE.match(s, j):
                    return j
                if not final and self._could_be_tag(j):
                    return None
            elif c in _END_PUNCT:
                k = j
                while k + 1 < n and s[k + 1] in _END_PUNCT:
                    k += 1
                while k + 1 < n and s[k + 1] in _CLOSERS:
                    k += 1
                if k + 1 >= n:
                    return n if final else None  # need one more char to decide
                nxt = s[k + 1]
                if nxt.isspace() or nxt == "[":
                    if c == "." and k == j and self._is_abbreviation(j):
                        continue
                    return k + 1
        return n if final else None

    def _could_be_tag(self, start: int) -> bool:
        """True if `[` at `start` has no `]` yet but may still become a tag."""
        rest = self._buf[start:]
        return "]" not in rest and len(rest) <= _MAX_TAG_LEN + 1 and "\n" not in rest

    def _is_abbreviation(self, dot: int) -> bool:
        i = dot
        while i > 0 and (self._buf[i - 1].isalpha() or self._buf[i - 1] == "."):
            i -= 1
        return self._buf[i:dot].lower() in _ABBREVIATIONS

    def _set_emotion(self, raw: str) -> None:
        emotion = parse_emotion(raw)
        if emotion is None:
            log.warning("invalid emotion tag", extra={"tag": raw})
        self._emotion = emotion

    def _emit(self, raw: str) -> Sentence | None:
        text = _TAG_RE.sub(" ", raw)
        text = _MARKDOWN_RE.sub("", text)
        text = _EMOJI_RE.sub("", text)
        text = _SPACES_RE.sub(" ", text).strip()
        text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
        emotion = self._emotion or Emotion.NEUTRAL
        self._emotion = None
        if not text:
            return None
        sentence = Sentence(idx=self._next_idx, text=text, emotion=emotion)
        self._next_idx += 1
        return sentence
