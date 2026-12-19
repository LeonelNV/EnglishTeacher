"""Roleplay calls (PLAN_V2.md, section 7.2): the scene's progress, the goal tracker,
the twist halfway through and the wrap-up once every goal is met."""

import logging
import random
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.services.llm_client import CallContext, LLMClient
from app.services.prompts import render_prompt
from app.services.scenarios import Goal, Scenario

log = logging.getLogger(__name__)

# App notes for Aria's next reply (see "Messages in square brackets" in tutor.md).
TWIST_NOTE = (
    "[Halfway through the scene: in this reply, bring in this complication naturally, "
    "in character: {twist}.]"
)
WRAP_UP_NOTE = (
    "[The learner has done everything they came to do. Answer them, then bring the scene "
    "to a natural close, in character, the way your role would say goodbye. Don't ask "
    "another question.]"
)


def _goal_lines(goals: Iterable[Goal], met: Iterable[str] | None = None) -> str:
    if met is None:
        return "\n".join(f"- {g.id}: {g.en}" for g in goals)
    done = set(met)
    return "\n".join(f"- [{'done' if g.id in done else 'pending'}] {g.en}" for g in goals)


@dataclass
class Scene:
    """A roleplay in progress. `met`: goal ids in the order they were met."""

    scenario: Scenario
    met: list[str] = field(default_factory=list)
    twist_used: bool = False
    # The scene was already told to close (a resumed call that was complete counts).
    wrapped_up: bool = False
    # Note for Aria's next reply (the twist or the wrap-up), taken by `take_note`.
    _note: str | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        known = {g.id for g in self.scenario.goals}
        self.met = [g for g in dict.fromkeys(self.met) if g in known]
        self.wrapped_up = self.wrapped_up or self.complete

    @property
    def complete(self) -> bool:
        return len(self.met) == len(self.scenario.goals)

    def pending(self) -> list[Goal]:
        return [g for g in self.scenario.goals if g.id not in self.met]

    def mark(self, goal_ids: Iterable[str]) -> list[str]:
        """Marks goals as met; returns the ones that were not met yet. Decides the
        note for the next reply: the wrap-up once all are met, else the twist once
        half are."""
        pending = {g.id for g in self.pending()}
        new = [g for g in dict.fromkeys(goal_ids) if g in pending]
        self.met.extend(new)
        if not new:
            return new
        if self.complete and not self.wrapped_up:
            self.wrapped_up = True
            self._note = WRAP_UP_NOTE
        elif (
            not self.complete
            and not self.twist_used
            and self.scenario.twists
            and 2 * len(self.met) >= len(self.scenario.goals)
        ):
            self.twist_used = True
            self._note = TWIST_NOTE.format(twist=random.choice(self.scenario.twists))
        return new

    def take_note(self) -> str | None:
        note, self._note = self._note, None
        return note

    @property
    def closing(self) -> bool:
        """Aria was already told to close the scene: her replies from here on are
        goodbyes, and the app ends the call after a moment of silence."""
        return self.wrapped_up and self._note is None

    def prompt(self) -> str:
        """The roleplay part of Aria's instructions, with each goal's status."""
        s = self.scenario
        return render_prompt(
            "modes/roleplay",
            ARIA_ROLE=s.aria_role,
            USER_ROLE=s.user_role,
            SETTING=s.setting,
            GOALS=_goal_lines(s.goals, self.met),
        )

    def update(self) -> dict[str, object]:
        """`goals.update` payload."""
        return {"type": "goals.update", "met": list(self.met), "complete": self.complete}


class GoalsOutput(BaseModel):
    met: list[str] = []


class GoalTracker:
    """A cheap LLM call after each learner answer: which pending goals it reached."""

    def __init__(self, llm: LLMClient, scenario: Scenario, character_name: str) -> None:
        self._llm = llm
        self._scenario = scenario
        self._name = character_name

    async def check(
        self,
        tutor_text: str,
        answer: str,
        pending: Sequence[Goal],
        ctx: CallContext | None = None,
    ) -> list[str]:
        """Ids of `pending` goals the answer reached. Raises LLMError on failure."""
        if not pending or not answer.strip():
            return []
        s = self._scenario
        system = render_prompt(
            "goals",
            CHARACTER_NAME=self._name,
            ARIA_ROLE=s.aria_role,
            USER_ROLE=s.user_role,
            SETTING=s.setting,
            GOALS=_goal_lines(pending),
        )
        user = (
            f'{self._name} said: "{tutor_text or "(nothing yet)"}"\nLearner\'s answer: "{answer}"'
        )
        output = await self._llm.complete_json(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            GoalsOutput,
            ctx,
        )
        ids = {g.id for g in pending}
        unknown = [g for g in output.met if g not in ids]
        if unknown:
            log.warning("goal tracker returned unknown ids", extra={"ids": unknown})
        return [g for g in output.met if g in ids]
