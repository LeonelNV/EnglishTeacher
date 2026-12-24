"""Measures the drill evaluator on invented answers (eval/drill_cases.yaml).

`uv run python -m scripts.eval_drills` grades each case with the evaluator of .env, with
the same prompt, level and praise phrases as a lesson. It reports:
- accuracy: answers that got exactly the right grade (target in PLAN_V2.md: 85 %);
- the two mistakes that hurt: unfair (a right answer not graded correct) and false
  praise (a wrong answer, or no answer, graded correct);
- feedback checks: praise starts with the given phrase, a first try doesn't get the
  whole answer, and there is feedback in Spanish;
- with `--repeat N`, the cases that don't always get the same grade.

Results are saved under data/eval/ (not in git). Every call is recorded and counts
toward the spend guard.

Don't run it while the Docker stack is serving a call: both write to data/tutor.db, and
SQLite shared between Windows and a container can fail with "disk I/O error".
"""

import argparse
import asyncio
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings
from app.services.container import build_container
from app.services.lessons import (
    DrillEval,
    DrillEvaluator,
    DrillResult,
    PlanDrill,
    praise_phrases,
    teachable,
)
from app.services.llm_client import CallContext
from app.services.scenarios import FREE_TALK_LEVEL, levels
from scripts.eval_roleplay import OUT_DIR

CASES = Path(__file__).resolve().parent.parent / "eval" / "drill_cases.yaml"
TARGET = 0.85
DEFAULT_PARALLEL = 5
GRADES: tuple[str, ...] = get_args(DrillResult)


# --- the set --------------------------------------------------------------------


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    drill: PlanDrill
    attempt: Literal[1, 2]
    answer: str = Field(min_length=1)
    grade: DrillResult
    uses_skill: bool | None = None
    why: str = Field(min_length=1)


def load_cases(path: Path = CASES) -> list[Case]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = [Case.model_validate(raw) for raw in data["cases"]]
    repeated = [i for i, n in Counter(c.id for c in cases).items() if n > 1]
    if repeated:
        raise ValueError(f"repeated ids: {', '.join(repeated)}")
    unknown = sorted({c.drill.skill for c in cases if not teachable(c.drill.skill)})
    if unknown:
        raise ValueError(f"not skills a lesson can teach: {', '.join(unknown)}")
    return cases


# --- scoring --------------------------------------------------------------------


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[\w']+", text.lower().replace("\u2019", "'")))


def feedback_problems(case: Case, praise: str, verdict: DrillEval) -> list[str]:
    """What is wrong with the feedback, given the grade the evaluator chose."""
    if verdict.result == "not_an_attempt":
        return []  # the app asks again; there is no feedback to check
    problems = []
    if verdict.result == "correct":
        if not verdict.feedback_en.startswith(praise):
            problems.append("praise")
    elif case.attempt == 1 and f" {_plain(case.drill.expected)} " in (
        f" {_plain(verdict.feedback_en)} "
    ):
        problems.append("gives_answer")
    if not verdict.feedback_es.strip():
        problems.append("no_spanish")
    return problems


@dataclass
class Graded:
    case: Case
    run: int
    verdict: DrillEval | None
    problems: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def got(self) -> str | None:
        return self.verdict.result if self.verdict else None

    @property
    def right(self) -> bool:
        return self.got == self.case.grade

    @property
    def unfair(self) -> bool:
        return self.case.grade == "correct" and self.got not in (None, "correct")

    @property
    def false_praise(self) -> bool:
        return self.case.grade != "correct" and self.got == "correct"


def summary(graded: Sequence[Graded]) -> dict[str, Any]:
    """Failed calls are counted apart, not as wrong grades."""
    done = [g for g in graded if g.verdict is not None]
    right = sum(g.right for g in done)
    skill_checks = [g for g in done if g.right and g.case.uses_skill is not None]
    seen: dict[str, set[str | None]] = {}
    for g in done:
        seen.setdefault(g.case.id, set()).add(g.got)
    return {
        "graded": len(done),
        "errors": len(graded) - len(done),
        "right": right,
        "accuracy": round(right / len(done), 3) if done else None,
        "unfair": sum(g.unfair for g in done),
        "false_praise": sum(g.false_praise for g in done),
        "uses_skill_right": sum(
            g.verdict is not None and g.verdict.uses_skill == g.case.uses_skill
            for g in skill_checks
        ),
        "uses_skill_checked": len(skill_checks),
        "feedback_problems": dict(Counter(p for g in done for p in g.problems)),
        "unstable": sorted(i for i, grades in seen.items() if len(grades) > 1),
        "confusion": {
            grade: dict(Counter(g.got for g in done if g.case.grade == grade)) for grade in GRADES
        },
    }


def print_report(graded: Sequence[Graded], cost: float) -> None:
    s = summary(graded)
    print(f"\n{'right grade':<20}" + "".join(f"{g:>19}" for g in GRADES))
    for grade in GRADES:
        row = s["confusion"][grade]
        print(f"{grade:<20}" + "".join(f"{row.get(g, 0):>19}" for g in GRADES))
    for g in graded:
        name = f"{g.case.id} (run {g.run})"
        if g.error is not None:
            print(f"\n{name}: error: {g.error}")
            continue
        assert g.verdict is not None
        if g.right and not g.problems:
            continue
        flag = " UNFAIR" if g.unfair else " FALSE PRAISE" if g.false_praise else ""
        print(f"\n{name}: {g.case.grade} -> {g.got}{flag} {' '.join(g.problems)}")
        print(f"    answer:   {g.case.answer}\n    feedback: {g.verdict.feedback_en}")
    accuracy = s["accuracy"]
    if accuracy is not None:
        met = "met" if accuracy >= TARGET else "NOT met"
        print(
            f"\nAccuracy: {s['right']}/{s['graded']} = {accuracy:.1%} (target {TARGET:.0%} {met})"
        )
    print(f"Unfair: {s['unfair']}. False praise: {s['false_praise']}. Errors: {s['errors']}.")
    print(f"uses_skill right: {s['uses_skill_right']}/{s['uses_skill_checked']}")
    print(f"Feedback problems: {s['feedback_problems'] or 'none'}")
    print(f"Not always the same grade: {', '.join(s['unstable']) or 'none'}")
    print(f"Cost: ${cost:.4f}")


# --- run ------------------------------------------------------------------------


async def grade_all(
    evaluator: DrillEvaluator, cases: Sequence[Case], repeat: int, run_id: str, parallel: int
) -> list[Graded]:
    """Every case `repeat` times, up to `parallel` at once. Each call is on its own, as in
    a lesson, so the order doesn't change the grades."""
    level = levels()[FREE_TALK_LEVEL]  # the level of every lesson
    phrases = praise_phrases()
    slots = asyncio.Semaphore(parallel)

    async def grade(case: Case, run: int, praise: str) -> Graded:
        async with slots:
            try:
                verdict = await evaluator.evaluate(
                    case.drill, case.answer, case.attempt, level, CallContext(run_id), praise
                )
            except Exception as exc:
                return Graded(case, run, None, error=repr(exc))
        return Graded(case, run, verdict, feedback_problems(case, praise, verdict))

    return await asyncio.gather(
        *(
            grade(case, run, phrases[(i + run) % len(phrases)])
            for run in range(1, repeat + 1)
            for i, case in enumerate(cases)
        )
    )


async def main_async(args: argparse.Namespace) -> int:
    settings = Settings()
    c = build_container(
        settings.model_copy(update={"analysis_enabled": False}),
        speech=lambda _s: (None, None),
        analysis_speech=lambda _s: None,
    )
    if c.drill_llm is None:
        print("No model for the drill evaluator in .env")
        return 1
    cases = load_cases(args.cases)
    if args.only:
        cases = [case for case in cases if case.id in args.only]
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    run_id = f"eval-drills-{stamp}"
    print(f"{run_id}: {len(cases)} cases x {args.repeat}, {c.drill_llm.model}", flush=True)
    graded = await grade_all(DrillEvaluator(c.drill_llm), cases, args.repeat, run_id, args.parallel)
    cost = sum(call.cost_usd for call in c.store.llm_calls_of([run_id]))
    print_report(graded, cost)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"drills-{stamp}.json"
    body = {
        "model": c.drill_llm.model,
        "summary": summary(graded),
        "cost_usd": round(cost, 6),
        "cases": [
            {
                **asdict(g),
                "case": g.case.model_dump(),
                "verdict": g.verdict.model_dump() if g.verdict else None,
            }
            for g in graded
        ],
    }
    out.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Results saved to {out}")
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--repeat", type=int, default=1, help="runs of the whole set")
    parser.add_argument("--only", nargs="*", help="only these case ids")
    parser.add_argument("--parallel", type=int, default=DEFAULT_PARALLEL, help="calls at once")
    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
