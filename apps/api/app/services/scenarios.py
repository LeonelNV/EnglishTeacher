"""Roleplay scenarios (PLAN_V2.md, section 7): one YAML file per scene in app/scenarios/.

The Spanish texts the learner sees (title, their role, goals, hint translations) live in
the YAML, not in the code.
"""

import re
from functools import cache
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "scenarios"

Level = Literal["A2", "B1", "B2"]
_ID = Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]


class Phrase(BaseModel):
    """A useful phrase for a goal: shown as a hint and, if unused, in the summary."""

    en: str
    es: str


class Goal(BaseModel):
    id: _ID
    es: str  # shown to the learner
    en: str  # for Aria and the goal tracker
    phrases: Annotated[list[Phrase], Field(min_length=1, max_length=2)]


class Scenario(BaseModel):
    id: _ID
    title_es: str
    title_en: str
    level: Level
    aria_role: str
    user_role: str
    user_role_es: str
    setting: str
    # Aria's first line, with emotion tags; spoken as written (no LLM call).
    opening_line: str
    goals: Annotated[list[Goal], Field(min_length=2)]
    twists: list[str] = []

    @model_validator(mode="after")
    def _unique_goal_ids(self) -> "Scenario":
        ids = [g.id for g in self.goals]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{self.id}: duplicate goal ids")
        return self

    def goal(self, goal_id: str) -> Goal | None:
        return next((g for g in self.goals if g.id == goal_id), None)

    def public(self) -> dict[str, object]:
        """What the app shows: the scene card, the goals checklist and the hints."""
        return {
            "id": self.id,
            "title_es": self.title_es,
            "title_en": self.title_en,
            "level": self.level,
            "user_role_es": self.user_role_es,
            "goals": [g.model_dump() for g in self.goals],
        }


def load_scenarios(directory: Path = SCENARIOS_DIR) -> dict[str, Scenario]:
    """Every scenario in `directory`, by id, sorted by level then file name. Raises on
    an invalid file or an id that doesn't match its file name."""
    found: list[Scenario] = []
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        scenario = Scenario.model_validate(data)
        if scenario.id != path.stem:
            raise ValueError(f"{path.name}: id {scenario.id!r} must match the file name")
        found.append(scenario)
    found.sort(key=lambda s: s.level)  # stable: keeps file order within a level
    return {s.id: s for s in found}


@cache
def scenarios() -> dict[str, Scenario]:
    return load_scenarios()


_WORD_RE = re.compile(r"[a-z0-9']+")


def _words(text: str) -> str:
    return " ".join(_WORD_RE.findall(text.lower().replace("\u2019", "'")))


def unused_phrases(scenario: Scenario, learner_text: str) -> list[Phrase]:
    """The scene's useful phrases the learner never said (word for word, ignoring case
    and punctuation)."""
    said = f" {_words(learner_text)} "
    return [
        phrase
        for goal in scenario.goals
        for phrase in goal.phrases
        if f" {_words(phrase.en)} " not in said
    ]


def call_mode(mode: str, scenario_id: str | None) -> dict[str, str | None]:
    """How the views name a call's mode: {"mode": "roleplay", "scene": "Ordering at a
    restaurant"}. A scene no longer in app/scenarios/ shows its id."""
    if mode != "roleplay" or scenario_id is None:
        return {"mode": mode, "scene": None}
    found = scenarios().get(scenario_id)
    return {"mode": mode, "scene": found.title_en if found else scenario_id}
