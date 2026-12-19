"""Emotion tags the tutor can use.

Must match apps/web/src/avatar/emotions.ts (checked by a test).
"""

from enum import StrEnum


class Emotion(StrEnum):
    NEUTRAL = "neutral"
    HAPPY = "happy"
    LAUGHING = "laughing"
    SURPRISED = "surprised"
    CURIOUS = "curious"
    THINKING = "thinking"
    EXPLAINING = "explaining"
    ENCOURAGING = "encouraging"
    CONFUSED = "confused"
    SAD = "sad"


# Tags the tutor sometimes makes up in a roleplay (measured with scripts/eval_roleplay.py:
# 9 % of the sentences), shown with the closest face instead of a neutral one.
ALIASES: dict[str, Emotion] = {
    "friendly": Emotion.HAPPY,
    "smiling": Emotion.HAPPY,
    "cheerful": Emotion.HAPPY,
    "warm": Emotion.HAPPY,
    "surprising": Emotion.SURPRISED,
    "reassuring": Emotion.ENCOURAGING,
    "apologizing": Emotion.SAD,
    "apologetic": Emotion.SAD,
    "sympathetic": Emotion.ENCOURAGING,
    "sympathizing": Emotion.ENCOURAGING,
}


def parse_emotion(raw: str) -> Emotion | None:
    """Returns the emotion for a tag body like ' Happy ' (or a known alias like
    'friendly'), or None if it is not a valid one."""
    tag = raw.strip().lower()
    try:
        return Emotion(tag)
    except ValueError:
        return ALIASES.get(tag)
