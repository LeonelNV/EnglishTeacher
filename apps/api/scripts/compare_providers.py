"""Runs the analyzer evaluation set with several providers and models (PLAN_V1.md, 7.1).

    uv run python -m scripts.compare_providers                  # every config, 1 run
    uv run python -m scripts.compare_providers --only nova --runs 2

Configurations live in eval/providers.yaml; cases in eval/analyzer_cases.yaml (only
reviewed ones unless --all). Prints a Markdown table: detection precision and recall,
skill accuracy of the errors found, invented corrections on answers with no errors,
latency p50 and estimated cost of a call. Paid calls count toward the spend guard.
"""

import argparse
import asyncio
import statistics
import sys
from pathlib import Path
from typing import Any

import yaml

from app.config import Settings
from app.services.container import build_container
from scripts.eval_analyzer import EVAL_DIR, Case, Score, evaluate, load_cases, selected

PROVIDERS = EVAL_DIR / "providers.yaml"
ANSWERS_PER_CALL = 15  # a ~10 minute call (the user's recorded calls: 7-14 answers)


def settings_for(base: Settings, config: dict[str, Any]) -> Settings:
    base_url = config.get("base_url", "")
    same_endpoint = config["provider"] == base.analyzer_provider and (
        base_url == base.analyzer_base_url
    )
    return base.model_copy(
        update={
            "analysis_enabled": True,
            "analyzer_provider": config["provider"],
            "analyzer_model": config["model"],
            "analyzer_base_url": base_url,
            "analyzer_api_key": base.analyzer_api_key if same_endpoint else "",
            "analyzer_reasoning_effort": config.get("reasoning_effort", ""),
        }
    )


def fmt(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.0f}%"


def row(name: str, score: Score, n_calls: int) -> str:
    skill = score.skill_ok / score.matched if score.matched else None
    latency = statistics.median(score.latencies_ms) if score.latencies_ms else None
    per_call = score.cost_usd / n_calls * ANSWERS_PER_CALL if n_calls else 0.0
    cells = [
        name,
        fmt(score.precision()),
        fmt(score.recall()),
        fmt(skill),
        f"{score.invented}/{score.clean_answers}",
        "—" if latency is None else f"{latency:.0f} ms",
        f"${per_call:.4f}",
        str(score.failures),
    ]
    return "| " + " | ".join(cells) + " |"


async def run(args: argparse.Namespace) -> int:
    base = Settings()
    configs = yaml.safe_load(PROVIDERS.read_text(encoding="utf-8"))
    if args.only:
        configs = [c for c in configs if args.only.lower() in c["name"].lower()]
    cases: list[Case] = selected(load_cases(), args.all)
    if not configs or not cases:
        print("nothing to run", file=sys.stderr)
        return 1
    lines = [
        f"{len(cases)} cases x {args.runs} run(s)",
        "",
        "| Analyzer | Precision | Recall | Skill | Invented | p50 | Cost per call "
        f"({ANSWERS_PER_CALL} answers) | Failures |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for config in configs:
        print(f"\n== {config['name']}", flush=True)
        container = build_container(
            settings_for(base, config),
            speech=lambda _s: (None, None),
            analysis_speech=lambda _s: None,
        )
        assert container.analyzer_llm is not None
        score = await evaluate(
            container.analyzer_llm,
            cases,
            args.runs,
            args.verbose,
            label="compare",
            rpm=config.get("rpm", 0),
        )
        lines.append(row(config["name"], score, len(cases) * args.runs))
        print(lines[-1], flush=True)
    print("\n" + "\n".join(lines))
    if args.out:
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", help="configs whose name contains this text")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--all", action="store_true", help="include cases not reviewed yet")
    parser.add_argument("--out", type=Path, help="also write the table to this file")
    parser.add_argument("-v", "--verbose", action="store_true")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
