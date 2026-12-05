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


def parse_emotion(raw: str) -> Emotion | None:
    """Returns the emotion for a tag body like ' Happy ', or None if it is not a valid one."""
    try:
        return Emotion(raw.strip().lower())
    except ValueError:
        return None
