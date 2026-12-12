"""Measures the error analyzer on labeled answers (eval/analyzer_cases.yaml).

1. `uv run --group speech python -m scripts.eval_analyzer draft` writes a draft of the
   set from the saved calls (SAVE_AUDIO=true): each answer as the analysis sees it
   (literal transcript), with the current analyzer's corrections as proposals.
   Review it: fix, remove or add errors, set `skip: true` on answers that cannot be
   judged from the text, and `reviewed: true` when a case is done.
2. `uv run python -m scripts.eval_analyzer run` runs the analyzer of .env on the
   reviewed cases and reports, per area:
   - detection: precision (corrections that are real errors) and recall (real
     errors found). A correction finds an error when they mark overlapping words;
   - classification: of the errors found, how many got an accepted skill and area;
   - invented corrections on answers with no errors.

A label accepts one skill or a list (`skill: [word_order, missing_subject]`) when
more than one is right. Each call is recorded and counts toward the spend guard.
"""

import argparse
import asyncio
import hashlib
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.config import Settings
from app.providers.llm import LLMError
from app.services.analyzer import Analysis, AnalyzedError, Analyzer, _words
from app.services.container import build_container
from app.services.llm_client import CallContext, LLMClient
from app.services.skills import AREAS, Area, area_of

EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"
CASES = EVAL_DIR / "analyzer_cases.yaml"
# Gemini's per-minute limit on this key answers 429 after ~14 quick calls.
DEFAULT_RPM = 10
RATE_LIMIT_WAITS_S = (20, 40, 60)


class Pacer:
    """Spaces calls to at most `rpm` per minute and retries rate-limited ones."""

    def __init__(self, rpm: float) -> None:
        self._interval = 60 / rpm if rpm > 0 else 0.0
        self._next = 0.0

    async def analyze(
        self, analyzer: Analyzer, tutor: str, answer: str, ctx: CallContext
    ) -> Analysis:
        loop = asyncio.get_running_loop()
        for wait in (*RATE_LIMIT_WAITS_S, None):
            delay = self._next - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            self._next = loop.time() + self._interval
            try:
                return await analyzer.analyze(tutor, answer, set(), ctx)
            except LLMError as exc:
                if wait is None or "429" not in str(exc):
                    raise
                print(f"  rate limited; waiting {wait} s", file=sys.stderr)
                await asyncio.sleep(wait)
        raise AssertionError("unreachable")


@dataclass
class Expected:
    original: str
    correction: str
    skills: list[str]

    @property
    def area(self) -> Area | None:
        return area_of(self.skills[0])


@dataclass
class Case:
    id: str
    tutor: str
    answer: str
    errors: list[Expected]
    skip: bool = False
    reviewed: bool = False


@dataclass
class Score:
    """Counts over every case and run; areas: expected area for recall, predicted for
    precision."""

    predicted: Counter[str] = field(default_factory=Counter)
    correct: Counter[str] = field(default_factory=Counter)  # predictions that found an error
    expected: Counter[str] = field(default_factory=Counter)
    found: Counter[str] = field(default_factory=Counter)  # expected errors that were found
    skill_ok: int = 0
    area_ok: int = 0
    clean_answers: int = 0
    invented: int = 0  # corrections on answers with no errors
    latencies_ms: list[float] = field(default_factory=list)
    cost_usd: float = 0.0
    failures: int = 0

    def add(self, other: "Score") -> None:
        for name in ("predicted", "correct", "expected", "found"):
            getattr(self, name).update(getattr(other, name))
        self.skill_ok += other.skill_ok
        self.area_ok += other.area_ok
        self.clean_answers += other.clean_answers
        self.invented += other.invented
        self.latencies_ms += other.latencies_ms
        self.cost_usd += other.cost_usd
        self.failures += other.failures

    def precision(self, area: str = "all") -> float | None:
        n = self._total(self.predicted, area)
        return self._total(self.correct, area) / n if n else None

    def recall(self, area: str = "all") -> float | None:
        n = self._total(self.expected, area)
        return self._total(self.found, area) / n if n else None

    @property
    def matched(self) -> int:
        return sum(self.found.values())

    @staticmethod
    def _total(counter: Counter[str], area: str) -> int:
        return sum(counter.values()) if area == "all" else counter[area]


def load_cases(path: Path = CASES) -> list[Case]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    cases = []
    for raw in data:
        errors = []
        for e in raw.get("errors") or []:
            skills = e["skill"] if isinstance(e["skill"], list) else [e["skill"]]
            unknown = [s for s in skills if area_of(s) is None]
            if unknown:
                raise ValueError(f"{raw['id']}: unknown skill {unknown}")
            errors.append(Expected(e["original"], e.get("correction", ""), skills))
        cases.append(
            Case(
                id=str(raw["id"]),
                tutor=raw.get("tutor", ""),
                answer=raw["answer"],
                errors=errors,
                skip=bool(raw.get("skip", False)),
                reviewed=bool(raw.get("reviewed", False)),
            )
        )
    return cases


def word_span(answer: list[str], phrase: str) -> set[int]:
    """Positions of `phrase`'s words in the answer: where it appears as consecutive words,
    else each of its words wherever it appears (a label copied a bit loosely)."""
    part = _words(phrase)
    n = len(part)
    for i in range(len(answer) - n + 1):
        if n and answer[i : i + n] == part:
            return set(range(i, i + n))
    return {i for i, w in enumerate(answer) if w in part}


def score_case(case: Case, predicted: list[AnalyzedError]) -> tuple[Score, list[str]]:
    """Matches predictions to labels one to one (largest overlap first). Returns the
    score and readable notes about what went wrong."""
    words = _words(case.answer)
    exp_spans = [word_span(words, e.original) for e in case.errors]
    pred_spans = [word_span(words, p.original) for p in predicted]
    pairs = sorted(
        (
            (len(es & ps), ei, pi)
            for ei, es in enumerate(exp_spans)
            for pi, ps in enumerate(pred_spans)
            if es & ps
        ),
        reverse=True,
    )
    matched: dict[int, int] = {}  # expected -> predicted
    used: set[int] = set()
    for _overlap, ei, pi in pairs:
        if ei not in matched and pi not in used:
            matched[ei] = pi
            used.add(pi)

    s = Score()
    notes: list[str] = []
    if not case.errors:
        s.clean_answers = 1
        s.invented = len(predicted)
    for pi, p in enumerate(predicted):
        s.predicted[p.area] += 1
        if pi in used:
            s.correct[p.area] += 1
        else:
            notes.append(f"invented  {p.original!r} -> {p.correction!r} ({p.skill})")
    for ei, e in enumerate(case.errors):
        area = e.area or "grammar"
        s.expected[area] += 1
        if ei not in matched:
            notes.append(f"missed    {e.original!r} -> {e.correction!r} ({'/'.join(e.skills)})")
            continue
        s.found[area] += 1
        p = predicted[matched[ei]]
        s.skill_ok += p.skill in e.skills
        s.area_ok += p.area == e.area
        if p.skill not in e.skills:
            notes.append(
                f"mislabel  {p.original!r}: {p.skill} ({p.area}), "
                f"expected {'/'.join(e.skills)} ({e.area})"
            )
    return s, notes


async def evaluate(
    llm: LLMClient,
    cases: list[Case],
    runs: int = 1,
    verbose: bool = False,
    label: str = "eval",
    rpm: float = DEFAULT_RPM,
) -> Score:
    analyzer = Analyzer(llm)
    pacer = Pacer(rpm)
    total = Score()
    for run in range(runs):
        for case in cases:
            ctx = CallContext(session_id=f"{label}-{case.id}", turn_idx=run)
            try:
                analysis = await pacer.analyze(analyzer, case.tutor, case.answer, ctx)
            except Exception as exc:  # counted, then the case scores as "found nothing"
                print(f"  {case.id}: analyzer failed: {exc}", file=sys.stderr)
                total.failures += 1
                predicted: list[AnalyzedError] = []
            else:
                predicted = analysis.errors
            score, notes = score_case(case, predicted)
            if ctx.record is not None:
                score.latencies_ms.append(ctx.record.total_ms)
                score.cost_usd += ctx.record.cost_usd or 0.0
            total.add(score)
            if verbose and notes:
                print(f"\n[{case.id}] {case.answer}")
                for note in notes:
                    print(f"  {note}")
    return total


def pct(value: float | None) -> str:
    return "  —" if value is None else f"{value * 100:3.0f}%"


def report(score: Score, runs: int, n_cases: int) -> None:
    print(f"\n{n_cases} cases x {runs} run(s)")
    print(f"{'':12s} precision  recall")
    for area in ("all", *AREAS):
        print(f"{area:12s} {pct(score.precision(area)):>9s}  {pct(score.recall(area)):>6s}")
    if score.matched:
        skill, area = score.skill_ok / score.matched, score.area_ok / score.matched
        print(
            f"classification of the {score.matched} errors found: "
            f"skill {pct(skill)}, area {pct(area)}"
        )
    if score.clean_answers:
        print(
            f"invented corrections on answers with no errors: {score.invented} "
            f"in {score.clean_answers} answers"
        )
    if score.latencies_ms:
        print(
            f"latency p50 {statistics.median(score.latencies_ms):.0f} ms | "
            f"cost ${score.cost_usd:.4f} | failures {score.failures}"
        )


SPLITS = ("all", "tune", "holdout")


def in_holdout(case_id: str) -> bool:
    """A fixed quarter of the cases, kept unseen while tuning the prompt."""
    return hashlib.sha1(case_id.encode()).digest()[0] % 4 == 0


def selected(cases: list[Case], include_unreviewed: bool, split: str = "all") -> list[Case]:
    chosen = [c for c in cases if not c.skip and (c.reviewed or include_unreviewed)]
    if split != "all":
        chosen = [c for c in chosen if in_holdout(c.id) == (split == "holdout")]
    left = sum(1 for c in cases if not c.reviewed and not c.skip)
    if left and not include_unreviewed:
        print(f"{left} cases not reviewed yet: left out (--all to include them)")
    return chosen


# --- draft ------------------------------------------------------------------


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


async def write_draft(settings: Settings, llm: LLMClient, out: Path, rpm: float) -> None:
    from app.services.audio_log import read_wav
    from app.services.container import build_analysis_stt
    from app.ws.analysis import VERBATIM_PROMPT
    from scripts.analysis_eval import load_answers, session_dirs

    stt = build_analysis_stt(settings)
    if stt is None:
        raise SystemExit("ANALYSIS_STT_MODEL is empty or STT_PROVIDER is not local")
    analyzer = Analyzer(llm)
    pacer = Pacer(rpm)
    cases: list[dict[str, Any]] = []
    for n_call, session_dir in enumerate(session_dirs(Path(settings.audio_dir), None), 1):
        for n, answer in enumerate(load_answers(session_dir), 1):
            texts = []
            for clip in answer.clips:
                transcript = await stt.transcribe(read_wav(clip), VERBATIM_PROMPT)
                texts.append(transcript.text.strip())
            text = " ".join(t for t in texts if t)
            if not text:
                continue
            ctx = CallContext(session_id=f"eval-draft-{session_dir.name}", turn_idx=n)
            analysis = await pacer.analyze(analyzer, answer.tutor_text, text, ctx)
            case: dict[str, Any] = {
                "id": f"call{n_call}-{n:02d}",
                "source": f"{session_dir.name[:8]}/{answer.clips[0].name}",
                "tutor": answer.tutor_text,
                "answer": text,
            }
            said = " ".join(answer.references)
            if said != " ".join(answer.heard):  # references.tsv corrected the STT
                case["said"] = said
            case["errors"] = [
                {"original": e.original, "correction": e.correction, "skill": e.skill}
                for e in analysis.errors
            ]
            case["reviewed"] = False
            cases.append(case)
            print(f"{case['id']}: {len(analysis.errors)} proposed")
    header = (
        "# Analyzer evaluation set (scripts/eval_analyzer.py). Draft from the saved calls:\n"
        "# `errors` are the analyzer's proposals. Fix, remove or add them; `skill` may be a\n"
        "# list when several are right. `skip: true` for answers that cannot be judged from\n"
        "# the text. `reviewed: true` when done. `said` (when present) is what you really\n"
        "# said, from references.tsv; the analyzer sees `answer`.\n\n"
    )
    body = yaml.safe_dump(cases, sort_keys=False, allow_unicode=True, width=100)
    await asyncio.to_thread(_write, out, header + body)
    print(f"\n{len(cases)} cases written to {out}")


async def main_async(args: argparse.Namespace) -> int:
    settings = Settings()
    container = build_container(
        settings.model_copy(update={"analysis_enabled": True}),
        speech=lambda _s: (None, None),
        analysis_speech=lambda _s: None,
    )
    assert container.analyzer_llm is not None
    if args.command == "draft":
        if args.out.exists() and not args.force:
            print(f"{args.out} exists: use --force to overwrite it", file=sys.stderr)
            return 1
        await write_draft(settings, container.analyzer_llm, args.out, args.rpm)
        return 0
    cases = selected(load_cases(args.cases), args.all, args.split)
    if not cases:
        print("no cases to run", file=sys.stderr)
        return 1
    score = await evaluate(container.analyzer_llm, cases, args.runs, args.verbose, rpm=args.rpm)
    report(score, args.runs, len(cases))
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--rpm", type=float, default=DEFAULT_RPM, help="max calls per minute")
    sub = parser.add_subparsers(dest="command", required=True)
    draft = sub.add_parser("draft", help="write a draft of the set from the saved calls")
    draft.add_argument("--out", type=Path, default=CASES)
    draft.add_argument("--force", action="store_true")
    run = sub.add_parser("run", help="run the analyzer on the set")
    run.add_argument("--cases", type=Path, default=CASES)
    run.add_argument("--runs", type=int, default=1)
    run.add_argument("--all", action="store_true", help="include cases not reviewed yet")
    run.add_argument(
        "--split", choices=SPLITS, default="all", help="tune: for prompt work; holdout: unseen"
    )
    run.add_argument("-v", "--verbose", action="store_true", help="show misses per case")
    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
