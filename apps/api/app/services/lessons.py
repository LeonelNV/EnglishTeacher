"""Lessons (PLAN_V2.md, section 6): a short lesson built from the learner's own errors.

A lesson call goes through four phases, driven by the session (app/ws/session.py):

1. warm-up: a free chat (LESSON_WARMUP_S) on topics that need the target skill; the
   usual analysis runs, so it counts as real use. Meanwhile the lesson plan (spoken
   explanation, Spanish rule card and drills) is written in the background;
2. explanation: Aria explains the skill in 3-4 simple sentences with the learner's real
   errors, and the app shows the rule in Spanish;
3. practice: LESSON_DRILLS spoken drills. Each answer is transcribed word for word and
   graded by an LLM evaluator; a wrong answer gets one more try;
4. wrap-up: Aria closes in a sentence or two and the call ends by itself.

The skill choice and the spaced review (Leitner boxes) are pure functions with tests,
like the skill score (scoring.py).
"""

import json
import logging
import random
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from app.emotions import Emotion
from app.models import ErrorRecord, LessonSession, SkillReview, SkillState
from app.services.llm_client import CallContext, LLMClient
from app.services.prompts import render_prompt
from app.services.scenarios import LevelSettings
from app.services.scoring import MIN_OBSERVATIONS_FOR_PROFILE
from app.services.sentence_parser import SentenceParser
from app.services.skills import area_of

log = logging.getLogger(__name__)

LESSON_SKILLS_FILE = Path(__file__).resolve().parent.parent / "lesson_skills.yaml"
PRAISE_FILE = Path(__file__).resolve().parent.parent / "lesson_praise.yaml"
# Real errors shown per skill (explanation and rule card).
EXAMPLES_PER_SKILL = 3
# Answers in a row that don't try the drill (questions, Spanish) before it counts as
# wrong and the lesson moves on. Asking to hear it again doesn't count.
MAX_STRAYS = 2
# "Can you repeat?", in English or Spanish. Only looked for in what the evaluator says is
# not an attempt, so an answer with "again" in it is graded as usual.
_ASKS_TO_REPEAT = re.compile(
    r"\b(repeat|again|one more time|once more|what did you say|pardon"
    r"|(did not|didn't|couldn't|can't) (hear|catch)"
    r"|rep[ií]t\w*|repet\w*|otra vez|de nuevo|no (te |lo |la )?(o[ií]|escuch)\w*)",
    re.IGNORECASE,
)

Phase = Literal["warmup", "explanation", "practice", "wrap_up"]
DrillType = Literal["transform", "use", "fix"]
DrillResult = Literal["correct", "partially_correct", "incorrect", "not_an_attempt"]
# Why a skill was chosen: its review is due, it is the weakest one, or the learner has
# no data yet (typical errors of Spanish speakers, app/lesson_skills.yaml).
Reason = Literal["due", "weakest", "starter"]

# App notes for Aria's replies (see "Messages in square brackets" in tutor.md).
WARMUP_OVER_NOTE = (
    "[The warm-up time is over. React to what the learner just said in one short "
    "sentence. Don't ask a question: the lesson starts right after your sentence.]"
)
OFF_TASK_NOTE = (
    "[The learner didn't try the exercise yet (they may have asked something, or not "
    "understood it). Reply to what they said in one or two short sentences; if they "
    "asked about the rule or a word, answer simply. Then give them the exercise again: "
    '"{instruction}"]'
)
WRAP_UP_NOTE = (
    "[The practice is over: {right} of {total} exercises right on the first try. In one "
    "or two sentences, tell the learner honestly and warmly how it went, and say goodbye. "
    "Don't ask a question.]"
)
# Scripted lines around the drills (spoken, with emotion tags).
TRY_AGAIN = "Try it again."
MOVE_ON = "[encouraging] No problem, let's try another one."
COULD_NOT_GRADE = "[thinking] Sorry, I didn't catch that. Could you say it again?"
_RESULT_EMOTION: dict[str, Emotion] = {
    "correct": Emotion.HAPPY,
    "partially_correct": Emotion.ENCOURAGING,
    "incorrect": Emotion.ENCOURAGING,
}


def _utc(value: datetime) -> datetime:
    """SQLite gives naive datetimes back: they were stored in UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _label(skill: str) -> str:
    return skill.replace("_", " ")


def teachable(skill: str) -> bool:
    """Grammar and vocabulary skills have a rule to teach; fluency and the catch-all
    `other_*` skills don't."""
    return area_of(skill) in ("grammar", "vocabulary") and not skill.startswith("other_")


# --- typical errors (app/lesson_skills.yaml) ----------------------------------------


class Example(BaseModel):
    original: str
    correction: str
    explanation_es: str


class StarterSkill(BaseModel):
    skill: str
    examples: list[Example] = Field(min_length=1, max_length=EXAMPLES_PER_SKILL)

    @field_validator("skill")
    @classmethod
    def _teachable(cls, skill: str) -> str:
        if not teachable(skill):
            raise ValueError(f"{skill!r} is not a grammar or vocabulary skill of skills.py")
        return skill


def load_starter(path: Path = LESSON_SKILLS_FILE) -> dict[str, StarterSkill]:
    """The typical errors per skill, in the order a new learner gets them."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    found: dict[str, StarterSkill] = {}
    for item in raw["skills"]:
        skill = StarterSkill.model_validate(item)
        if skill.skill in found:
            raise ValueError(f"{path.name}: {skill.skill} is listed twice")
        found[skill.skill] = skill
    if not found:
        raise ValueError(f"{path.name}: no skills")
    return found


@cache
def starter_skills() -> dict[str, StarterSkill]:
    return load_starter()


def load_praise(path: Path = PRAISE_FILE) -> list[str]:
    """What Aria says when an answer is right (app/lesson_praise.yaml)."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    phrases = [str(p).strip() for p in raw["praise"] if str(p).strip()]
    if len(set(phrases)) < 2:
        raise ValueError(f"{path.name}: at least two different phrases are needed")
    return list(dict.fromkeys(phrases))


@cache
def praise_phrases() -> tuple[str, ...]:
    return tuple(load_praise())


# --- skill choice ------------------------------------------------------------------


@dataclass(frozen=True)
class SkillChoice:
    skill: str
    area: str
    reason: Reason
    score: float | None  # None: not enough data (a starter skill)
    n_observations: int
    next_due: datetime | None  # its scheduled review, if it had a lesson before

    def public(self) -> dict[str, Any]:
        return {
            "skill": self.skill,
            "area": self.area,
            "reason": self.reason,
            "score": round(self.score, 3) if self.score is not None else None,
            "n_observations": self.n_observations,
            "next_due": self.next_due.isoformat() if self.next_due else None,
        }


def _review_rank(review: SkillReview | None, now: datetime) -> int:
    """0: its review is due; 1: never reviewed; 2: reviewed, next review later."""
    if review is None:
        return 1
    return 0 if _utc(review.next_due) <= now else 2


def choose_skills(
    states: Sequence[SkillState],
    reviews: Sequence[SkillReview],
    now: datetime,
    n: int,
    starter: Sequence[str] | None = None,
    min_observations: int = MIN_OBSERVATIONS_FOR_PROFILE,
) -> list[SkillChoice]:
    """The `n` skills the next lesson teaches (PLAN_V2.md, section 6.2).

    Candidates are teachable skills with at least `min_observations`, ordered by: a
    due review first, then never reviewed, then reviewed with the next review later;
    within each, the lowest score first. When there are fewer than `n` candidates, the
    rest come from `starter` (typical errors, in their order, due reviews first)."""
    review_of = {r.skill: r for r in reviews}

    def next_due(skill: str) -> datetime | None:
        review = review_of.get(skill)
        return _utc(review.next_due) if review else None

    known = [s for s in states if s.n_observations >= min_observations and teachable(s.skill)]
    known.sort(
        key=lambda s: (_review_rank(review_of.get(s.skill), now), s.score, -s.n_observations)
    )
    chosen = [
        SkillChoice(
            skill=s.skill,
            area=s.area,
            reason="due" if _review_rank(review_of.get(s.skill), now) == 0 else "weakest",
            score=s.score,
            n_observations=s.n_observations,
            next_due=next_due(s.skill),
        )
        for s in known[: max(0, n)]
    ]
    if len(chosen) < n:
        taken = {c.skill for c in chosen}
        observations = {s.skill: s.n_observations for s in states}
        order = list(starter if starter is not None else starter_skills())
        fill = sorted(
            (s for s in order if s not in taken),
            key=lambda s: (_review_rank(review_of.get(s), now), order.index(s)),
        )
        chosen += [
            SkillChoice(
                skill=s,
                area=area_of(s) or "grammar",
                reason="starter",
                score=None,
                n_observations=observations.get(s, 0),
                next_due=next_due(s),
            )
            for s in fill[: n - len(chosen)]
        ]
    return chosen


def lesson_examples(
    skill: str, errors: Sequence[ErrorRecord], starter: Mapping[str, StarterSkill] | None = None
) -> tuple[list[Example], bool]:
    """Up to EXAMPLES_PER_SKILL of the learner's own errors of `skill` (most recent
    first, each sentence once), or the typical ones when they have none. Returns the
    examples and whether they are the learner's own. `errors`: oldest first."""
    own: list[Example] = []
    seen: set[str] = set()
    for e in reversed(errors):
        key = e.original.strip().lower()
        if e.skill != skill or key in seen:
            continue
        seen.add(key)
        own.append(
            Example(original=e.original, correction=e.correction, explanation_es=e.explanation_es)
        )
        if len(own) == EXAMPLES_PER_SKILL:
            break
    if own:
        return own, True
    typical = (starter if starter is not None else starter_skills()).get(skill)
    return (list(typical.examples) if typical else []), False


# --- spaced review (Leitner) -----------------------------------------------------------


def lesson_passed(first_results: Sequence[str], warmup_errors: int, ratio: float) -> bool:
    """A lesson goes well with at least `ratio` of the drills right on the first try and
    no error of the skill during the warm-up (PLAN_V2.md, section 6.4)."""
    if not first_results:
        return False
    right = sum(r == "correct" for r in first_results)
    return warmup_errors == 0 and right / len(first_results) >= ratio


def next_review(
    box: int | None, passed: bool, now: datetime, days: Sequence[int]
) -> tuple[int, datetime]:
    """The skill's box and next review after a lesson. A skill without a review is in
    box 1. A good lesson moves it up a box (at most the last); a bad one, back to 1.
    `days[i]`: days until the next review in box i + 1."""
    if not days:
        raise ValueError("no review intervals")
    current = min(max(box or 1, 1), len(days))
    new = min(current + 1, len(days)) if passed else 1
    return new, now + timedelta(days=days[new - 1])


def demoted(now: datetime, days: Sequence[int]) -> tuple[int, datetime]:
    """An error of a reviewed skill in any call sends it back to box 1."""
    return next_review(1, False, now, days)


# --- lesson plan and drill evaluator (LLM) -------------------------------------------


@dataclass
class LessonTarget:
    """A skill the lesson teaches, with what the app knew when the lesson started."""

    skill: str
    area: str
    reason: Reason
    score_before: float | None
    examples: list[Example]
    own_examples: bool

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["examples"] = [e.model_dump() for e in self.examples]
        return data

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "LessonTarget":
        return cls(
            skill=data["skill"],
            area=data["area"],
            reason=data["reason"],
            score_before=data.get("score_before"),
            examples=[Example.model_validate(e) for e in data.get("examples", [])],
            own_examples=bool(data.get("own_examples")),
        )


class PlanSkill(BaseModel):
    skill: str
    title_es: str = Field(min_length=1, max_length=80)
    rule_es: str = Field(min_length=1, max_length=500)
    # The examples for the rule card, checked by the plan's model: the analyzer's
    # explanation of an old error can be wrong, and a wrong correction is left out.
    examples: list[Example] = Field(default_factory=list, max_length=EXAMPLES_PER_SKILL)


class PlanDrill(BaseModel):
    skill: str
    type: DrillType
    # What Aria says to set the task. For `transform` and `fix`, without the sentence:
    # she says it after, as a quote.
    instruction: str = Field(min_length=1, max_length=400)
    # The sentence to change or fix, or the question (`use`).
    shown: str = Field(min_length=1, max_length=240)
    expected: str = Field(min_length=1, max_length=240)
    # The task in Spanish, for the screen (empty in plans from before it existed).
    task_es: str = Field(default="", max_length=240)

    @property
    def quotes_sentence(self) -> bool:
        """Aria says the sentence as a quote: one to change or fix, not her question."""
        return self.type != "use"


class LessonPlan(BaseModel):
    skills: list[PlanSkill] = Field(min_length=1)
    explanation: str = Field(min_length=1, max_length=1500)
    drills: list[PlanDrill] = Field(min_length=1, max_length=10)


def _skill_key(skill: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", skill.lower()).strip("_")


def fit_plan(plan: LessonPlan, skills: Sequence[str], drills: int) -> LessonPlan:
    """Keeps the plan to the lesson's skills and number of drills. Skill ids are
    matched loosely ("Collocations" is collocations); rule cards with other ids are
    taken in order. A drill of another skill is given to the lesson's skills in turn.
    The screen text of a drill never shows its answer. Raises ValueError when a skill
    has no rule card or the explanation has no sentence."""
    by_key = {_skill_key(s): s for s in skills}
    cards: dict[str, PlanSkill] = {}
    for card in plan.skills:
        skill = by_key.get(_skill_key(card.skill))
        if skill is not None and skill not in cards:
            cards[skill] = card.model_copy(update={"skill": skill})
    unmatched = [c for c in plan.skills if _skill_key(c.skill) not in by_key]
    for skill in skills:
        if skill not in cards and unmatched:
            cards[skill] = unmatched.pop(0).model_copy(update={"skill": skill})
    missing = [s for s in skills if s not in cards]
    if missing:
        ids = [c.skill for c in plan.skills]
        raise ValueError(f"plan has no rule card for {missing} (it has {ids})")
    parser = SentenceParser()
    if not [*parser.feed(plan.explanation), *parser.flush()]:
        raise ValueError("plan has an empty explanation")
    fitted = [
        _without_sentence(
            _hide_answer(
                d.model_copy(
                    update={"skill": by_key.get(_skill_key(d.skill), skills[i % len(skills)])}
                )
            )
        )
        for i, d in enumerate(plan.drills[:drills])
    ]
    return plan.model_copy(update={"skills": [cards[s] for s in skills], "drills": fitted})


def _task_line(drill: PlanDrill) -> str:
    """What Aria says for a drill: the task, then the sentence in quotes (the app lights
    it up while she says it) or her question."""
    tag = f"[{Emotion.EXPLAINING.value}]"
    if drill.quotes_sentence:
        return f'{tag} {drill.instruction} {tag} "{drill.shown}"'
    if _contains(_words(drill.instruction), _words(drill.shown)):
        return f"{tag} {drill.instruction}"  # the question is already in it
    return f"{tag} {drill.instruction} {tag} {drill.shown}"


def _without_sentence(drill: PlanDrill) -> PlanDrill:
    """The instruction without the sentence the model sometimes left in it ("Fix this
    sentence: He go home."): Aria says the sentence apart, as a quote."""
    if not drill.quotes_sentence:
        return drill
    sentence = drill.shown.strip().rstrip(".!?")
    match = re.search(re.escape(sentence), drill.instruction, re.I) if sentence else None
    if match is None:
        return drill
    task = (drill.instruction[: match.start()] + drill.instruction[match.end() :]).strip(" .:,;")
    if not _HAS_LETTERS.search(task):
        task = _DEFAULT_TASK[drill.type]
    elif task[-1] not in ".!?":
        task += "."
    return drill.model_copy(update={"instruction": task})


_HAS_LETTERS = re.compile(r"[A-Za-z]{3,}")
_DEFAULT_TASK: dict[DrillType, str] = {
    "transform": "Change this sentence.",
    "fix": "Fix this sentence.",
    "use": "Answer this question.",
}


def _hide_answer(drill: PlanDrill) -> PlanDrill:
    """The screen must not give the answer away: text in brackets ("It depends
    [on] the weather.") becomes a blank, and if the answer is still there, the screen shows
    the spoken instruction instead."""
    shown = re.sub(r"\s*\[[^\]]*\]", " ___", drill.shown).strip()
    if _words(drill.expected) and _contains(_words(shown), _words(drill.expected)):
        shown = drill.instruction
    return drill if shown == drill.shown else drill.model_copy(update={"shown": shown})


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _contains(words: list[str], part: list[str]) -> bool:
    n = len(part)
    return any(words[i : i + n] == part for i in range(len(words) - n + 1))


def _skills_for_plan(targets: Sequence[LessonTarget]) -> str:
    """The skills and their examples for the plan's prompt: only the error and its
    correction. The analyzer's explanation of an old error is left out on purpose:
    the model copied it, even when it was wrong."""
    lines = []
    for t in targets:
        whose = (
            "the learner's own errors" if t.own_examples else "typical errors, not the learner's"
        )
        lines.append(f'- id "{t.skill}" ({_label(t.skill)}, {t.area}), {whose}:')
        lines += [f'  - "{e.original}" -> "{e.correction}"' for e in t.examples]
        if not t.examples:
            lines.append("  - (no examples: use typical ones)")
    return "\n".join(lines)


class LessonPlanner:
    """Writes the explanation, the rule cards and the drills: one LLM call per lesson,
    during the warm-up."""

    def __init__(self, llm: LLMClient, character_name: str) -> None:
        self._llm = llm
        self._name = character_name

    async def plan(
        self,
        targets: Sequence[LessonTarget],
        level: LevelSettings,
        drills: int,
        ctx: CallContext | None = None,
    ) -> LessonPlan:
        """Raises LLMError (or ValueError for an unusable plan) on failure."""
        system = render_prompt(
            "lesson_plan",
            LEVEL=level.learner,
            CHARACTER_NAME=self._name,
            SKILLS=_skills_for_plan(targets),
            EMOTIONS=", ".join(e.value for e in Emotion),
            DRILLS=str(drills),
        )
        output = await self._llm.complete_json(
            [{"role": "system", "content": system}, {"role": "user", "content": "Write it."}],
            LessonPlan,
            ctx,
        )
        return fit_plan(output, [t.skill for t in targets], drills)


class DrillEval(BaseModel):
    result: DrillResult
    uses_skill: bool = False
    feedback_en: str = Field(default="", max_length=400)
    feedback_es: str = Field(default="", max_length=400)


# What the model must send: a grade with its feedback. Now and then it closes the
# sentence early ("You used ") and leaves the rest empty: LLMClient asks again. (Not a
# docstring: that would go to the model with the schema.)
class DrillReply(DrillEval):
    @model_validator(mode="after")
    def _has_feedback(self) -> "DrillReply":
        if self.result != "not_an_attempt" and not self.feedback_es.strip():
            raise ValueError("feedback_en must be complete and feedback_es can't be empty")
        return self


class DrillEvaluator:
    """Grades one spoken answer to a drill (JSON validated with Pydantic)."""

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    async def evaluate(
        self,
        drill: PlanDrill,
        answer: str,
        attempt: int,
        level: LevelSettings,
        ctx: CallContext | None = None,
        praise: str = "Correct!",
    ) -> DrillEval:
        """Raises LLMError on failure. An empty answer is no attempt (no LLM call).
        `praise`: how the feedback starts if the answer is right (each call is on its
        own, so the model can't vary it: the lesson does)."""
        if not answer.strip():
            return DrillEval(result="not_an_attempt")
        last = attempt >= 2
        system = render_prompt(
            "drill_eval",
            LEVEL=level.learner,
            SKILL=_label(drill.skill),
            TYPE=drill.type,
            INSTRUCTION=drill.instruction,
            SHOWN=drill.shown,
            EXPECTED=drill.expected,
            ATTEMPT="2" if last else "1",
            PRAISE=praise,
            ATTEMPT_RULE=(
                "this was the last try, so say the right answer"
                if last
                else "give a hint, without saying the whole answer"
            ),
        )
        return await self._llm.complete_json(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": f'Learner\'s answer: "{answer}"'},
            ],
            DrillReply,
            ctx,
        )


# --- the lesson in progress --------------------------------------------------------------


@dataclass(frozen=True)
class Say:
    """A scripted part of a reply (with emotion tags): no model call."""

    text: str


@dataclass(frozen=True)
class Ask:
    """A part of a reply the tutor model writes, with an app note for it."""

    note: str | None = None


Segment = Say | Ask


@dataclass
class Attempt:
    """One graded answer, for the drill card and the summary."""

    n: int  # 1-based drill
    attempt: int
    skill: str
    answer: str
    result: DrillResult
    feedback_es: str


@dataclass
class Lesson:
    """A lesson in progress: its phase, plan and drill results (PLAN_V2.md, 6.3)."""

    targets: list[LessonTarget]
    warmup_s: float
    drills: int
    started_at: datetime
    phase: Phase = "warmup"
    plan: LessonPlan | None = None
    drill_idx: int = 0
    attempt: int = 1
    # First-try result of each drill done, in order.
    first_results: list[str] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)
    # When each phase started, in seconds since the lesson started.
    timings: dict[str, float] = field(default_factory=dict)
    # The learner asked to skip the rest of the warm-up.
    skip: bool = False
    # Answers in a row that didn't try the current drill.
    strays: int = 0

    def __post_init__(self) -> None:
        self.timings.setdefault("warmup", 0.0)

    # --- state ---------------------------------------------------------------

    @property
    def skills(self) -> list[str]:
        return [t.skill for t in self.targets]

    @property
    def starter(self) -> bool:
        return any(t.reason == "starter" for t in self.targets)

    @property
    def label(self) -> str:
        return " and ".join(_label(s) for s in self.skills)

    def next_praise(self, phrases: Sequence[str] | None = None) -> str:
        """How Aria says "right" next: the lesson's own order of the phrases (the same
        after a resume), one per right answer so far, none repeated until all were used."""
        order = list(praise_phrases() if phrases is None else phrases)
        random.Random(int(self.started_at.timestamp())).shuffle(order)
        right = sum(a.result == "correct" for a in self.attempts)
        return order[right % len(order)]

    @property
    def answers_are_drills(self) -> bool:
        """The learner's answers are drill answers (graded, not analyzed). From the
        explanation on: someone who talks over it is answering the first drill."""
        return self.phase in ("explanation", "practice")

    @property
    def closing(self) -> bool:
        """Aria wraps up or already said goodbye: the app ends the call after it."""
        return self.phase == "wrap_up"

    @property
    def current_drill(self) -> PlanDrill | None:
        if self.plan is None or self.drill_idx >= len(self.plan.drills):
            return None
        return self.plan.drills[self.drill_idx]

    @property
    def right(self) -> int:
        return sum(r == "correct" for r in self.first_results)

    def warmup_left_s(self, now: datetime) -> float:
        return max(0.0, self.warmup_s - (now - self.started_at).total_seconds())

    def warmup_over(self, now: datetime) -> bool:
        """Time for the explanation: the warm-up is over (or skipped) and the plan is
        ready. Without a plan the chat just goes on."""
        if self.phase != "warmup" or self.plan is None:
            return False
        return self.skip or self.warmup_left_s(now) <= 0

    def _enter(self, phase: Phase, now: datetime) -> None:
        self.phase = phase
        self.timings[phase] = round((now - self.started_at).total_seconds(), 1)

    # --- transitions ------------------------------------------------------------

    def start_explanation(self, now: datetime) -> list[Segment]:
        """The reply that ends the warm-up: a short reaction (unless the learner skipped
        it), the explanation and the first drill."""
        assert self.plan is not None
        self._enter("explanation", now)
        reaction: list[Segment] = [] if self.skip else [Ask(WARMUP_OVER_NOTE)]
        return [*reaction, Say(self.plan.explanation), Say(self._drill_line())]

    def explanation_done(self, now: datetime) -> bool:
        """The explanation reply is over (heard or talked over): the practice starts.
        Returns True if the phase changed."""
        if self.phase != "explanation":
            return False
        self._enter("practice", now)
        return True

    def _drill_line(self) -> str:
        assert self.plan is not None
        drill = self.plan.drills[self.drill_idx]
        last = len(self.plan.drills) - 1
        intro = (
            "First one."
            if self.drill_idx == 0
            else "Last one."
            if self.drill_idx == last
            else "Next one."
        )
        return f"[{Emotion.EXPLAINING.value}] {intro} {_task_line(drill)}"

    def _repeat_line(self, drill: PlanDrill) -> str:
        return f"[{Emotion.EXPLAINING.value}] Sure, here it is again. {_task_line(drill)}"

    def advance(self, graded: DrillEval | None, answer: str, now: datetime) -> list[Segment]:
        """Records the grade of an answer to the current drill and returns Aria's reply:
        the feedback, then another try, the next drill or the wrap-up. `graded` None:
        the evaluator failed (the learner is asked to say it again; no try counted)."""
        drill = self.current_drill
        assert drill is not None and self.plan is not None
        if graded is None:
            return [Say(COULD_NOT_GRADE)]
        n = self.drill_idx + 1
        result: DrillResult = graded.result
        if result == "not_an_attempt":
            if _ASKS_TO_REPEAT.search(answer):
                return [Say(self._repeat_line(drill))]
            self.strays += 1
            if self.strays < MAX_STRAYS:
                return [Ask(OFF_TASK_NOTE.format(instruction=drill.instruction))]
            result = "incorrect"  # stuck on it: move on
        stuck = graded.result == "not_an_attempt"
        self.attempts.append(
            Attempt(n, self.attempt, drill.skill, answer, result, graded.feedback_es)
        )
        if self.attempt == 1:
            self.first_results.append(result)
        if stuck:
            line = MOVE_ON
        else:
            text = graded.feedback_en.strip() or ("Nice!" if result == "correct" else "Not quite.")
            line = f"[{_RESULT_EMOTION[result].value}] {text}"
        if result != "correct" and self.attempt == 1 and not stuck:
            self.attempt, self.strays = 2, 0
            return [Say(f"{line} {TRY_AGAIN}")]
        self.drill_idx, self.attempt, self.strays = self.drill_idx + 1, 1, 0
        if self.current_drill is not None:
            return [Say(line), Say(self._drill_line())]
        self._enter("wrap_up", now)
        total = len(self.first_results)
        return [Say(line), Ask(WRAP_UP_NOTE.format(right=self.right, total=total))]

    # --- Aria's instructions and the app's view ----------------------------------------

    def prompt(self) -> str:
        """The lesson part of Aria's instructions for the current phase."""
        if self.phase == "warmup" or self.plan is None:
            return render_prompt("modes/lesson_warmup", SKILLS=self.label)
        if self.phase == "wrap_up":
            result = f"{self.right} of {len(self.first_results)} exercises right on the first try"
            return render_prompt("modes/lesson_wrap_up", SKILLS=self.label, RESULT=result)
        drill = self.current_drill
        rules = "\n".join(f"- {s.title_es}: {s.rule_es}" for s in self.plan.skills)
        return render_prompt(
            "modes/lesson_practice",
            SKILLS=self.label,
            RULES=rules,
            DRILL_N=str(self.drill_idx + 1),
            DRILLS=str(len(self.plan.drills)),
            DRILL=drill.instruction if drill else "",
        )

    def update(self, now: datetime) -> dict[str, Any]:
        """`lesson.update` payload: the whole state the lesson screen shows."""
        payload: dict[str, Any] = {
            "type": "lesson.update",
            "phase": self.phase,
            "skills": [
                {"skill": t.skill, "area": t.area, "reason": t.reason, "score": t.score_before}
                for t in self.targets
            ],
            "starter": self.starter,
            "warmup_s": self.warmup_s,
            "warmup_left_s": round(self.warmup_left_s(now)) if self.phase == "warmup" else 0,
            "ready": self.plan is not None,
            "explanation": None,
            "drill": None,
            "attempts": [asdict(a) for a in self.attempts],
            "right": self.right,
            "drills": len(self.plan.drills) if self.plan else self.drills,
        }
        if self.plan is not None and self.phase != "warmup":
            cards = {s.skill: s for s in self.plan.skills}
            payload["explanation"] = [
                {
                    "skill": t.skill,
                    "title_es": cards[t.skill].title_es,
                    "rule_es": cards[t.skill].rule_es,
                    "own_examples": t.own_examples,
                    "examples": [e.model_dump() for e in self.examples(t)],
                }
                for t in self.targets
            ]
        drill = self.current_drill
        if drill is not None and self.answers_are_drills:
            payload["drill"] = {
                "n": self.drill_idx + 1,
                "skill": drill.skill,
                "type": drill.type,
                "shown": drill.shown,
                "instruction": drill.instruction,
                "task_es": drill.task_es,
                "attempt": self.attempt,
            }
        return payload

    def examples(self, target: LessonTarget) -> list[Example]:
        """The rule card's examples: the ones the plan checked, if it has any."""
        card = (
            next((s for s in self.plan.skills if s.skill == target.skill), None)
            if self.plan
            else None
        )
        return card.examples if card is not None and card.examples else target.examples

    # --- storage ---------------------------------------------------------------

    def to_row(self, row: LessonSession) -> LessonSession:
        """Copies the state into its database row (a resumed call continues from it)."""
        row.target_skills = ",".join(self.skills)
        row.starter = self.starter
        row.phase = self.phase
        row.phase_timings = json.dumps(self.timings)
        row.details = json.dumps(
            {
                "targets": [t.to_json() for t in self.targets],
                "plan": self.plan.model_dump() if self.plan else None,
                "attempts": [asdict(a) for a in self.attempts],
                "skip": self.skip,
            }
        )
        row.drill_idx = self.drill_idx
        row.attempt = self.attempt
        row.first_results = ",".join(self.first_results)
        return row

    @classmethod
    def from_row(cls, row: LessonSession, warmup_s: float, drills: int) -> "Lesson":
        details = json.loads(row.details or "{}")
        plan = details.get("plan")
        phase = (
            row.phase if row.phase in ("warmup", "explanation", "practice", "wrap_up") else "warmup"
        )
        return cls(
            targets=[LessonTarget.from_json(t) for t in details.get("targets", [])],
            warmup_s=warmup_s,
            drills=drills,
            started_at=_utc(row.created_at),
            # A call cut off during the explanation continues with the practice.
            phase="practice" if phase == "explanation" else phase,  # type: ignore[arg-type]
            plan=LessonPlan.model_validate(plan) if plan else None,
            drill_idx=row.drill_idx,
            attempt=row.attempt,
            first_results=[r for r in row.first_results.split(",") if r],
            attempts=[Attempt(**a) for a in details.get("attempts", [])],
            timings=json.loads(row.phase_timings or "{}"),
            skip=bool(details.get("skip")),
        )


def targets_for(
    choices: Iterable[SkillChoice],
    errors: Sequence[ErrorRecord],
    starter: Mapping[str, StarterSkill] | None = None,
) -> list[LessonTarget]:
    """The lesson's skills with their examples (the learner's own when there are)."""
    targets = []
    for c in choices:
        examples, own = lesson_examples(c.skill, errors, starter)
        targets.append(LessonTarget(c.skill, c.area, c.reason, c.score, examples, own))
    return targets
