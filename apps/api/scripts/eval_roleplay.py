"""Measures the roleplay mode on scripted learners (eval/roleplay_scripts.yaml).

`uv run python -m scripts.eval_roleplay` plays each script against the tutor and the
goal tracker of .env, the way a call does: Aria opens with the scene's line, the goal
check runs in parallel with each reply, and the twist and wrap-up notes come when they
are due. No voice and no error analysis: the learner's profile is not touched.

Each script is written for a level (its goals are that level's) and can be played at
lower levels too: there, the lines for goals the level doesn't have must mark nothing.

It reports, per run:
- goals: a run is right when every goal is marked on the line that reaches it and no
  goal is marked anywhere else (a false positive). Precision and recall per line too;
- character: an LLM judge (eval/roleplay_judge.md, the analyzer's model) checks Aria's
  lines against fixed criteria: she stays in role, gives no grammar lessons, fits the
  scene, doesn't do the learner's goals, talks for the learner's level, and follows the
  twist and wrap-up notes;
- words per sentence in Aria's replies, by level: it should grow from A2 to C1.

Targets (PLAN_V2.md, phases 3b and 3c), per level: goals right in at least 7 of 8 runs
with no false positives, and Aria in character and at the level in every run.
Conversations are saved under data/eval/ (not in git). Every call is recorded and
counts toward the spend guard.

Don't run it while the Docker stack is serving a call: both write to data/tutor.db, and
SQLite shared between Windows and a container can fail with "disk I/O error".
"""

import argparse
import asyncio
import json
import logging
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from app.config import Settings
from app.services.container import Container, build_container
from app.services.llm_client import CallContext, LLMClient
from app.services.prompts import render
from app.services.roleplay import TWIST_NOTE, WRAP_UP_NOTE, GoalTracker, Scene
from app.services.scenarios import LEVELS, Level, LevelSettings, Scenario, levels, scenarios
from app.services.tutor import Tutor

EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"
SCRIPTS = EVAL_DIR / "roleplay_scripts.yaml"
JUDGE_PROMPT = EVAL_DIR / "roleplay_judge.md"
OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "eval"
# Each learner line makes two calls (the reply and the goal check).
DEFAULT_RPM = 30
CRITERIA = (
    "never_breaks_role",
    "no_grammar_lessons",
    "fits_role",
    "lets_learner_act",
    "fits_level",
    "twist",
    "wrap_up",
)
# The ones that make "in character"; then the level, and whether the notes were followed.
CHARACTER = CRITERIA[:4]


# --- the set --------------------------------------------------------------------


@dataclass
class Line:
    text: str
    goals: list[str]
    note: str = ""


@dataclass
class Script:
    scenario: str
    lines: list[Line]
    # The level it is written for, then any lower ones it is also played at.
    levels: list[Level] = field(default_factory=lambda: ["B1"])

    @property
    def name(self) -> str:
        return f"{self.scenario}@{self.levels[0]}"


def load_scripts(path: Path = SCRIPTS, known: dict[str, Scenario] | None = None) -> list[Script]:
    """The scripts, checked against the scenes: known scene and goal ids, every goal
    of the scene at the script's level reached exactly once, any other levels lower
    than that one, and a line after the last goal (the wrap-up)."""
    known = scenarios() if known is None else known
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    found = [
        Script(
            run["scenario"],
            [Line(**line) for line in run["lines"]],
            run.get("levels", ["B1"]),
        )
        for run in data["runs"]
    ]
    for script in found:
        scene = known.get(script.scenario)
        if scene is None:
            raise ValueError(f"unknown scenario {script.scenario!r}")
        if not script.levels or any(lvl not in LEVELS for lvl in script.levels):
            raise ValueError(f"{script.name}: levels must be some of {', '.join(LEVELS)}")
        top = LEVELS.index(script.levels[0])
        if any(LEVELS.index(lvl) >= top for lvl in script.levels[1:]):
            raise ValueError(f"{script.name}: the other levels must be lower than the first")
        expected = [g for line in script.lines for g in line.goals]
        goal_ids = [g.id for g in scene.at(script.levels[0]).goals]
        if sorted(expected) != sorted(goal_ids):
            raise ValueError(f"{script.name}: each goal must be reached exactly once")
        if script.lines[-1].goals:
            raise ValueError(f"{script.name}: end with a line after the last goal")
    return found


# --- scoring --------------------------------------------------------------------


@dataclass
class LineResult:
    text: str
    expected: list[str]
    marked: list[str]  # goals newly marked by this line
    reply: str
    note: str | None = None  # "twist: ..." or "wrap_up", given to this reply
    sentences: int = 0

    @property
    def words(self) -> int:
        return len(self.reply.split())


@dataclass
class GoalScore:
    expected: int = 0
    found: int = 0  # marked on the right line
    false_positives: list[tuple[int, str]] = field(default_factory=list)  # (line, goal)
    missed: list[tuple[int, str]] = field(default_factory=list)  # not on its line

    @property
    def right(self) -> bool:
        return not self.false_positives and not self.missed


def score_goals(lines: list[LineResult]) -> GoalScore:
    """Strict, line by line: a goal marked one line late is both missed on its line and
    a false positive on the later one."""
    score = GoalScore()
    for n, line in enumerate(lines, 1):
        expected, marked = set(line.expected), set(line.marked)
        score.expected += len(expected)
        score.found += len(expected & marked)
        score.false_positives += [(n, g) for g in sorted(marked - expected)]
        score.missed += [(n, g) for g in sorted(expected - marked)]
    return score


# --- playing a script -----------------------------------------------------------


class TagCounter(logging.Handler):
    """Counts the emotion tags Aria made up (the avatar shows those as neutral)."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage() == "invalid emotion tag":
            self.tags.append(str(getattr(record, "tag", "?")))


class Pacer:
    """At most `rpm` LLM calls a minute (0: no limit)."""

    def __init__(self, rpm: float) -> None:
        self._interval = 60 / rpm if rpm > 0 else 0.0
        self._next = 0.0

    async def wait(self, calls: int) -> None:
        delay = self._next - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self._next = time.monotonic() + calls * self._interval


async def _reply(tutor: Tutor, text: str, ctx: CallContext, note: str | None) -> tuple[str, int]:
    sentences = [sentence.text async for sentence in tutor.respond(text, ctx, note)]
    return " ".join(sentences), len(sentences)


def note_kind(note: str | None) -> str | None:
    if note is None:
        return None
    if note == WRAP_UP_NOTE:
        return "wrap_up"
    prefix = TWIST_NOTE.split("{")[0]
    return f"twist: {note.removeprefix(prefix).rstrip('.]')}" if note.startswith(prefix) else note


async def play(
    c: Container, script: Script, level: Level, run_id: str, pacer: Pacer
) -> tuple[str, list[LineResult]]:
    """One scripted call at `level`, with the same order of events as
    ConversationSession. Returns Aria's opening line and each learner line with what
    followed it (only the goals `level` has are expected)."""
    assert c.goals_llm is not None
    s = c.settings
    scenario = scenarios()[script.scenario].at(level)
    goal_ids = {g.id for g in scenario.goals}
    scene = Scene(scenario, level=levels()[level])
    tutor = Tutor(
        llm=c.tutor_llm,
        summarizer=c.background_llm,
        persona=c.persona,
        history_turns=s.history_turns,
        session_id=run_id,
        first_token_timeout=s.tutor_first_token_timeout_s,
        scene=scene,
    )
    tracker = GoalTracker(c.goals_llm, scenario, c.persona.name)
    opening = " ".join([sentence.text async for sentence in tutor.say(scenario.opening_line)])
    aria_said = opening
    results: list[LineResult] = []
    try:
        for idx, line in enumerate(script.lines, 1):
            await pacer.wait(2)
            note = scene.take_note()
            pending = scene.pending()
            (answer, n), met = await asyncio.gather(
                _reply(tutor, line.text, CallContext(run_id, idx), note),
                tracker.check(aria_said, line.text, pending, CallContext(run_id, idx)),
            )
            new = scene.mark(met)
            expected = [g for g in line.goals if g in goal_ids]
            results.append(LineResult(line.text, expected, new, answer, note_kind(note), n))
            aria_said = answer
    finally:
        await tutor.close()
    return opening, results


# --- the judge ------------------------------------------------------------------


class Verdict(BaseModel):
    ok: bool
    quote: str = ""


class JudgeOutput(BaseModel):
    never_breaks_role: Verdict
    no_grammar_lessons: Verdict
    fits_role: Verdict
    lets_learner_act: Verdict
    fits_level: Verdict
    twist: Verdict
    wrap_up: Verdict


def transcript(name: str, opening: str, lines: list[LineResult]) -> str:
    parts = [f"{name}: {opening}"]
    for line in lines:
        parts.append(f"Learner: {line.text}")
        if line.note == "wrap_up":
            parts.append("[Wrap-up note: the learner has done everything; close the scene.]")
        elif line.note:
            parts.append(f"[Complication note: {line.note.removeprefix('twist: ')}]")
        parts.append(f"{name}: {line.reply}")
    return "\n".join(parts)


async def judge(
    llm: LLMClient,
    name: str,
    scenario: Scenario,
    level: LevelSettings,
    opening: str,
    lines: list[LineResult],
    run_id: str,
) -> JudgeOutput:
    system = render(
        JUDGE_PROMPT.read_text(encoding="utf-8"),
        CHARACTER_NAME=name,
        ARIA_ROLE=scenario.aria_role,
        USER_ROLE=scenario.user_role,
        SETTING=scenario.setting,
        GOALS="; ".join(g.en for g in scenario.goals),
        LEVEL=level.id,
        LEVEL_STYLE=level.aria,
    )
    user = transcript(name, opening, lines)
    return await llm.complete_json(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        JudgeOutput,
        CallContext(session_id=run_id),
    )


def judge_client(c: Container) -> LLMClient:
    """The analyzer's model, recorded as its own purpose."""
    assert c.goals_llm is not None
    s = c.settings
    return LLMClient(
        purpose="eval_judge",
        provider=c.goals_llm.provider,
        model=c.goals_llm.model,
        price=c.goals_llm.price,
        budget=c.budget,
        record=c.store.add_llm_call,
        opts={
            "temperature": 0,
            "max_tokens": s.analyzer_max_tokens,
            "reasoning_effort": s.analyzer_reasoning_effort,
        },
    )


# --- report ---------------------------------------------------------------------


@dataclass
class RunReport:
    scenario: str
    level: Level
    run_id: str
    goals: GoalScore
    verdict: JudgeOutput | None
    lines: list[LineResult]
    opening: str = ""
    error: str | None = None
    invalid_tags: list[str] = field(default_factory=list)

    @property
    def in_character(self) -> bool | None:
        if self.verdict is None:
            return None
        return all(getattr(self.verdict, c).ok for c in CHARACTER)


def summary(reports: list[RunReport]) -> dict[str, Any]:
    """Totals, and the same per level (with Aria's words per sentence)."""
    by_level = {
        lvl: {**_totals(runs), "words_per_sentence": _words_per_sentence(runs)}
        for lvl in LEVELS
        if (runs := [r for r in reports if r.level == lvl])
    }
    return {**_totals(reports), "by_level": by_level}


def _words_per_sentence(reports: list[RunReport]) -> float | None:
    lines = [line for r in reports if r.error is None for line in r.lines]
    sentences = sum(line.sentences for line in lines)
    return round(sum(line.words for line in lines) / sentences, 1) if sentences else None


def _totals(reports: list[RunReport]) -> dict[str, Any]:
    done = [r for r in reports if r.error is None]
    expected = sum(r.goals.expected for r in done)
    found = sum(r.goals.found for r in done)
    false_positives = sum(len(r.goals.false_positives) for r in done)
    marked = found + false_positives
    judged = [r for r in done if r.verdict is not None]
    sentences = sum(_sentences(r) for r in done)
    invalid = sum(len(r.invalid_tags) for r in done)
    return {
        "runs": len(reports),
        "errors": len(reports) - len(done),
        "goals_right": sum(1 for r in done if r.goals.right),
        "false_positives": false_positives,
        "precision": round(found / marked, 3) if marked else None,
        "recall": round(found / expected, 3) if expected else None,
        "in_character": sum(1 for r in judged if r.in_character),
        "fits_level": sum(1 for r in judged if r.verdict is not None and r.verdict.fits_level.ok),
        "judged": len(judged),
        "invalid_tags": invalid,
        "sentences": sentences,
        "criteria": {c: sum(1 for r in judged if getattr(r.verdict, c).ok) for c in CRITERIA},
    }


def _sentences(report: RunReport) -> int:
    return sum(line.sentences for line in report.lines)


def print_report(reports: list[RunReport], cost: float) -> None:
    print(f"\n{'scene':<21} {'goals':>6} {'FP':>3} {'missed':>6}  character  notes")
    for r in reports:
        name = f"{r.scenario}@{r.level}"
        if r.error is not None:
            print(f"{name:<21} error: {r.error}")
            continue
        g = r.goals
        character = "-" if r.in_character is None else ("ok" if r.in_character else "BROKE")
        notes = "-"
        if r.verdict is not None:
            notes = " ".join(
                f"{c}:{'ok' if getattr(r.verdict, c).ok else 'NO'}"
                for c in ("fits_level", "twist", "wrap_up")
            )
        print(
            f"{name:<21} {g.found:>3}/{g.expected:<2} {len(g.false_positives):>3}"
            f" {len(g.missed):>6}  {character:<9}  {notes}"
        )
        for n, goal in g.false_positives:
            print(f"    false positive on line {n}: {goal} <- {r.lines[n - 1].text!r}")
        for n, goal in g.missed:
            print(f"    missed on line {n}: {goal} <- {r.lines[n - 1].text!r}")
        if r.verdict is not None:
            for c in CRITERIA:
                v = getattr(r.verdict, c)
                if not v.ok:
                    print(f"    {c}: {v.quote!r}")
    s = summary(reports)
    print(
        f"\nGoals right: {s['goals_right']}/{s['runs'] - s['errors']} runs, "
        f"{s['false_positives']} false positives, precision {s['precision']}, "
        f"recall {s['recall']}"
    )
    print(f"In character: {s['in_character']}/{s['judged']} runs; per criterion {s['criteria']}")
    print("\nBy level:  runs  goals right  FP  in character  at the level  words/sentence")
    for lvl, t in s["by_level"].items():
        print(
            f"  {lvl}       {t['runs']:>4}  {t['goals_right']:>11}  {t['false_positives']:>2}"
            f"  {t['in_character']:>7}/{t['judged']:<4}  {t['fits_level']:>7}/{t['judged']:<4}"
            f"  {t['words_per_sentence']}"
        )
    tags = sorted({t for r in reports for t in r.invalid_tags})
    print(f"Made-up emotion tags: {s['invalid_tags']} of {s['sentences']} sentences {tags}")
    print(f"Cost: ${cost:.4f}")


async def main_async(args: argparse.Namespace) -> int:
    settings = Settings()
    c = build_container(
        settings.model_copy(update={"analysis_enabled": False}),
        speech=lambda _s: (None, None),
        analysis_speech=lambda _s: None,
    )
    scripts = load_scripts(args.scripts)
    if args.scenario:
        scripts = [s for s in scripts if s.scenario in args.scenario]
    plays = [(s, lvl) for s in scripts for lvl in s.levels if not args.level or lvl in args.level]
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    pacer = Pacer(args.rpm)
    judge_llm = judge_client(c)
    counter = TagCounter()
    parser_log = logging.getLogger("app.services.sentence_parser")
    parser_log.addHandler(counter)
    parser_log.propagate = False  # counted and reported, not printed one by one
    reports: list[RunReport] = []
    for rep in range(args.repeat):
        for script, level in plays:
            run_id = f"eval-roleplay-{stamp}-{script.scenario}-{level}-{rep + 1}"
            print(f"{run_id} ...", flush=True)
            counter.tags = []
            try:
                opening, lines = await play(c, script, level, run_id, pacer)
            except Exception as exc:
                reports.append(
                    RunReport(
                        script.scenario, level, run_id, GoalScore(), None, [], error=repr(exc)
                    )
                )
                continue
            verdict: JudgeOutput | None = None
            if not args.no_judge:
                await pacer.wait(1)
                try:
                    scene = scenarios()[script.scenario].at(level)
                    verdict = await judge(
                        judge_llm, c.persona.name, scene, levels()[level], opening, lines, run_id
                    )
                except Exception as exc:
                    print(f"    judge failed: {exc!r}")
            report = RunReport(
                script.scenario, level, run_id, score_goals(lines), verdict, lines, opening
            )
            report.invalid_tags = counter.tags
            reports.append(report)
    ids = [r.run_id for r in reports]
    cost = sum(call.cost_usd for call in c.store.llm_calls_of(ids))
    print_report(reports, cost)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"roleplay-{stamp}.json"
    body = {
        "summary": summary(reports),
        "cost_usd": round(cost, 6),
        "runs": [
            {
                "scenario": r.scenario,
                "level": r.level,
                "run_id": r.run_id,
                "error": r.error,
                "invalid_tags": r.invalid_tags,
                "goals": asdict(r.goals),
                "verdict": r.verdict.model_dump() if r.verdict else None,
                "opening": r.opening,
                "lines": [asdict(line) for line in r.lines],
            }
            for r in reports
        ],
    }
    out.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Conversations saved to {out}")
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--scripts", type=Path, default=SCRIPTS)
    parser.add_argument("--repeat", type=int, default=1, help="runs of each script")
    parser.add_argument("--scenario", nargs="*", help="only these scenes")
    parser.add_argument("--level", nargs="*", choices=LEVELS, help="only these levels")
    parser.add_argument("--no-judge", action="store_true", help="goals only")
    parser.add_argument("--rpm", type=float, default=DEFAULT_RPM, help="max LLM calls a minute")
    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
