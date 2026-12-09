"""Closed list of skills the analyzer can report (PLAN_V1.md, section 8).

A skill outside the list becomes `other_<area>` and is logged, so the list can grow
from real data. Keep names short, snake_case and stable: they are keys in the profile.
"""

import logging
import re
from typing import Literal

log = logging.getLogger(__name__)

Area = Literal["grammar", "vocabulary", "fluency"]
AREAS: tuple[Area, ...] = ("grammar", "vocabulary", "fluency")

SKILLS: dict[Area, tuple[str, ...]] = {
    "grammar": (
        "articles",
        "prepositions",
        "verb_tense",
        "past_simple",
        "past_simple_irregular",
        "present_perfect",
        "present_continuous",
        "future_forms",
        "third_person_s",
        "subject_verb_agreement",
        "missing_subject",
        "plurals",
        "countable_uncountable",
        "pronouns",
        "possessives",
        "word_order",
        "questions",
        "negation",
        "modal_verbs",
        "gerund_infinitive",
        "comparatives",
        "conditionals",
        "relative_clauses",
    ),
    "vocabulary": (
        "word_choice",
        "false_friends",
        "collocations",
        "phrasal_verbs",
        "idioms",
        "word_form",
    ),
    "fluency": (
        "unnatural_phrasing",
        "incomplete_sentence",
    ),
}

_AREA_OF = {skill: area for area, skills in SKILLS.items() for skill in skills}
_NON_WORD = re.compile(r"[^a-z0-9]+")


def other_skill(area: Area) -> str:
    return f"other_{area}"


def all_skills() -> list[str]:
    return [*_AREA_OF, *(other_skill(a) for a in AREAS)]


def area_of(skill: str) -> Area | None:
    if skill in _AREA_OF:
        return _AREA_OF[skill]
    for area in AREAS:
        if skill == other_skill(area):
            return area
    return None


def normalize_skill(skill: str, area: Area) -> tuple[str, Area]:
    """Maps the analyzer's skill to the closed list. A known skill keeps its own area
    (the model sometimes files "collocations" under grammar); an unknown one becomes
    `other_<area>`."""
    key = _NON_WORD.sub("_", skill.strip().lower()).strip("_")
    known = area_of(key)
    if known is not None:
        return key, known
    log.info("unknown skill from the analyzer", extra={"skill": skill, "area": area})
    return other_skill(area), area


def skills_for_prompt() -> str:
    """The list as the analyzer prompt shows it."""
    return "\n".join(f"- {area}: {', '.join(skills)}" for area, skills in SKILLS.items())
