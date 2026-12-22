"""Roleplay scenarios (PLAN_V2.md, section 7): one YAML file per scene in app/scenarios/.

The Spanish texts the learner sees (title, their role, goals, hint translations) live in
the YAML, not in the code. Every scene can be played at each level in app/levels.yaml:
a goal shows up from its `from` level on, so higher levels have more (and harder) goals.
"""

import re
from functools import cache
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "scenarios"
LEVELS_FILE = Path(__file__).resolve().parent.parent / "levels.yaml"

Level = Literal["A2", "B1", "B2", "C1"]
LEVELS: tuple[Level, ...] = ("A2", "B1", "B2", "C1")
# A roleplay without a level: the app's first choice, and every call from before
# levels existed (those scenes had the B1 goals).
DEFAULT_LEVEL: Level = "B1"
# Free talk has no level choice yet: Aria talks to an intermediate learner.
FREE_TALK_LEVEL: Level = "B1"
_ID = Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]


class Phrase(BaseModel):
    """A useful phrase for a goal: shown as a hint and, if unused, in the summary."""

    en: str
    es: str


class Goal(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: _ID
    es: str  # shown to the learner
    en: str  # for Aria and the goal tracker
    phrases: Annotated[list[Phrase], Field(min_length=1, max_length=2)]
    # The first level that has this goal (`from:` in the YAML).
    from_level: Level = Field(default="A2", alias="from")

    def at(self, level: Level) -> bool:
        return LEVELS.index(self.from_level) <= LEVELS.index(level)


class LevelSettings(BaseModel):
    """How a level changes a roleplay (app/levels.yaml)."""

    id: Level
    # For tutor.md: "a Spanish-speaking learner whose English is at {learner}".
    learner: str
    # For modes/roleplay.md: how Aria talks and how easy she makes the scene.
    aria: str
    # Aria's voice speed, relative to TTS_SPEED.
    speech_speed: Annotated[float, Field(gt=0.5, le=1.5)] = 1.0
    # Silence between Aria's sentences.
    pause_ms: Annotated[int, Field(ge=0, le=2000)] = 350
    # A hint shows by itself after this many seconds of silence (0 = only on request).
    hint_after_s: Annotated[float, Field(ge=0)] = 8.0

    def public(self) -> dict[str, object]:
        return {"id": self.id, "hint_after_s": self.hint_after_s}


def load_levels(path: Path = LEVELS_FILE) -> dict[Level, LevelSettings]:
    """Every level, in order. Raises unless the file has exactly A2, B1, B2 and C1."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    found = {key: LevelSettings.model_validate({"id": key, **value}) for key, value in data.items()}
    if tuple(found) != LEVELS:
        raise ValueError(f"{path.name}: expected levels {', '.join(LEVELS)} in that order")
    return {lvl.id: lvl for lvl in found.values()}


@cache
def levels() -> dict[Level, LevelSettings]:
    return load_levels()


def level_settings(level_id: str | None) -> LevelSettings:
    """The level with this id; DEFAULT_LEVEL if None or unknown (a call from before
    levels existed)."""
    return next((lvl for lvl in levels().values() if lvl.id == level_id), levels()[DEFAULT_LEVEL])


class Scenario(BaseModel):
    id: _ID
    title_es: str
    title_en: str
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

    @model_validator(mode="after")
    def _goals_at_every_level(self) -> "Scenario":
        if sum(g.at("A2") for g in self.goals) < 2:
            raise ValueError(f"{self.id}: needs at least 2 goals at A2")
        return self

    def goal(self, goal_id: str) -> Goal | None:
        return next((g for g in self.goals if g.id == goal_id), None)

    def at(self, level: Level) -> "Scenario":
        """The scene as played at `level`: only the goals that level has."""
        return self.model_copy(update={"goals": [g for g in self.goals if g.at(level)]})

    def public(self) -> dict[str, object]:
        """What the app shows: the scene card, the goals checklist and the hints. Each
        goal says its first level (`from`); the app shows the ones of the chosen level."""
        return {
            "id": self.id,
            "title_es": self.title_es,
            "title_en": self.title_en,
            "user_role_es": self.user_role_es,
            "goals": [g.model_dump(by_alias=True) for g in self.goals],
        }


def load_scenarios(directory: Path = SCENARIOS_DIR) -> dict[str, Scenario]:
    """Every scenario in `directory`, by id, in file name order. Raises on an invalid
    file or an id that doesn't match its file name."""
    found: list[Scenario] = []
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        scenario = Scenario.model_validate(data)
        if scenario.id != path.stem:
            raise ValueError(f"{path.name}: id {scenario.id!r} must match the file name")
        found.append(scenario)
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


def call_mode(
    mode: str, scenario_id: str | None, level: str | None = None
) -> dict[str, str | None]:
    """How the views name a call's mode: {"mode": "roleplay", "scene": "Ordering at a
    restaurant", "level": "B1"}. A scene no longer in app/scenarios/ shows its id; a
    roleplay from before levels existed was B1 (it had the B1 goals)."""
    if mode != "roleplay" or scenario_id is None:
        return {"mode": mode, "scene": None, "level": None}
    found = scenarios().get(scenario_id)
    return {
        "mode": mode,
        "scene": found.title_en if found else scenario_id,
        "level": level or DEFAULT_LEVEL,
    }
