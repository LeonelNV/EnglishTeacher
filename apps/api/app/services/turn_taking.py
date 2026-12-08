"""Does a transcribed learner turn sound finished?

Learners pause a lot mid-sentence ("Well, I like fantasy, so right now I'm..."), and
the browser's VAD ends the turn after a fixed silence. When the transcript sounds
unfinished the session waits a little longer before answering (TURN_HOLD_S); if the
learner goes on, both parts are answered together.

Whisper helps here: it writes "..." when speech trails off. The word lists cover what
it leaves without that mark: fillers, and connectors or determiners that almost
never end an English sentence. Words that often do ("so", "well", "too", "am") are
left out on purpose: a missed pause costs one early reply, a false one costs a
second of waiting on every turn.
"""

import re

_FILLERS = frozenset({"um", "umm", "uh", "uhh", "uhm", "er", "erm", "ah", "eh", "hmm", "mm"})
# Only "unfinished" when the whole turn is made of them: "Well..." / "So," / "Like".
_STARTERS = frozenset({"well", "so", "like", "and", "but"})
_CONNECTORS = frozenset(
    {
        "and",
        "but",
        "or",
        "because",
        "cause",
        "the",
        "a",
        "an",
        "my",
        "your",
        "his",
        "her",
        "their",
        "our",
        "of",
        "with",
        "if",
        "than",
        "i",
        "i'm",
        "when",
        "while",
    }
)
_WORD = re.compile(r"[a-z']+")
_CURLY_APOSTROPHE = "\N{RIGHT SINGLE QUOTATION MARK}"


def looks_unfinished(text: str) -> bool:
    text = text.strip()
    if not text:
        return False
    if text.endswith(("...", "…", "-", "—", ",")):
        return True
    if text.endswith(("?", "!")):
        return False
    words = _WORD.findall(text.lower().replace(_CURLY_APOSTROPHE, "'"))
    if not words:
        return False
    if all(w in _FILLERS or w in _STARTERS for w in words):
        return True
    last = words[-1]
    return last in _FILLERS or last in _CONNECTORS
