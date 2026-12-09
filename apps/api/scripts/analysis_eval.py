"""Runs the error analysis on a saved call (SAVE_AUDIO=true) to review what it flags.

Each answer gets the analysis of the server: the literal Whisper pass
(ANALYSIS_STT_MODEL with the verbatim prompt) and the analyzer LLM of .env. Fragments
of one answer (the learner paused and went on) are joined, as in a live call.

    uv run --group speech python -m scripts.analysis_eval            # every session
    uv run --group speech python -m scripts.analysis_eval -s 53ef --text reference

`--text reference` analyzes what you really said (references.tsv, see
scripts/stt_eval.py) instead of the literal transcript: it tells analyzer mistakes
apart from transcription mistakes. Each LLM call is recorded and counts toward the
spend guard, like in a call.
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass, field
from pathlib import Path

from app.config import Settings
from app.providers.stt import STTProvider
from app.services.analyzer import UNSURE_BELOW, Analyzer
from app.services.audio_log import read_manifest, read_wav
from app.services.container import build_analysis_stt, build_container
from app.services.llm_client import CallContext
from app.ws.analysis import VERBATIM_PROMPT

REFERENCES = "references.tsv"


@dataclass
class Answer:
    tutor_text: str
    clips: list[Path] = field(default_factory=list)
    heard: list[str] = field(default_factory=list)  # what the conversation STT wrote
    references: list[str] = field(default_factory=list)


def read_references(session_dir: Path) -> dict[str, str]:
    path = session_dir / REFERENCES
    if not path.exists():
        return {}
    pairs = (line.split("\t", 1) for line in path.read_text(encoding="utf-8").splitlines())
    return {p[0]: p[1].strip() for p in pairs if len(p) == 2}


def load_answers(session_dir: Path) -> list[Answer]:
    """Groups the clips of each answer: a fragment's STT context is the tutor's words
    followed by the learner's earlier fragments."""
    references = read_references(session_dir)
    answers: list[Answer] = []
    for record in read_manifest(session_dir):
        context, text = record.get("context", ""), record["text"]
        current = answers[-1] if answers else None
        if current is not None and current.heard and context.endswith(current.heard[-1]):
            answer = current
        else:
            answer = Answer(tutor_text=context)
            answers.append(answer)
        answer.clips.append(session_dir / record["file"])
        answer.heard.append(text)
        answer.references.append(references.get(record["file"], text))
    return answers


async def analyze_session(
    session_dir: Path, analyzer: Analyzer, literal_stt: STTProvider | None
) -> float:
    cost = 0.0
    for n, answer in enumerate(load_answers(session_dir), 1):
        unsure: set[str] = set()
        if literal_stt is None:
            text = " ".join(answer.references)
        else:
            texts = []
            for clip in answer.clips:
                transcript = await literal_stt.transcribe(read_wav(clip), VERBATIM_PROMPT)
                texts.append(transcript.text.strip())
                unsure |= {w.text for w in transcript.words if w.probability < UNSURE_BELOW}
            text = " ".join(texts)
        ctx = CallContext(session_id=f"eval-{session_dir.name}", turn_idx=n)
        analysis = await analyzer.analyze(answer.tutor_text, text, unsure, ctx)
        if ctx.record is not None:
            cost += ctx.record.cost_usd or 0.0
        print(f"\n[{n}] Aria: {answer.tutor_text[-90:]}")
        print(f"    said: {' '.join(answer.references)}")
        if literal_stt is not None:
            note = f"  (unsure: {', '.join(sorted(unsure))})" if unsure else ""
            print(f"    analyzed: {text}{note}")
        for e in analysis.errors:
            print(f"    x {e.skill} (sev {e.severity}): {e.original!r} -> {e.correction!r}")
            print(f"      {e.explanation_es}")
        if analysis.well_used:
            print(f"    ok {', '.join(skill for skill, _ in analysis.well_used)}")
    return cost


def session_dirs(root: Path, prefix: str | None) -> list[Path]:
    return sorted(
        d for d in root.iterdir() if d.is_dir() and (not prefix or d.name.startswith(prefix))
    )


async def run(args: argparse.Namespace) -> int:
    settings = Settings()
    container = build_container(
        settings.model_copy(update={"analysis_enabled": True}),
        speech=lambda _s: (None, None),
        analysis_speech=lambda _s: None,
    )
    assert container.analyzer_llm is not None
    analyzer = Analyzer(container.analyzer_llm)
    literal_stt = build_analysis_stt(settings) if args.text == "literal" else None
    if args.text == "literal" and literal_stt is None:
        print("ANALYSIS_STT_MODEL is empty or STT_PROVIDER is not local", file=sys.stderr)
        return 1
    sessions = session_dirs(Path(settings.audio_dir), args.session)
    total = 0.0
    for session_dir in sessions:
        print(f"\n=== {session_dir.name} ({args.text})")
        total += await analyze_session(session_dir, analyzer, literal_stt)
    print(f"\nanalyzer cost: ${total:.5f}  (recorded spend: ${container.budget.spent():.4f})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("-s", "--session", help="session folder (or its first characters)")
    parser.add_argument("--text", choices=["literal", "reference"], default="literal")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
