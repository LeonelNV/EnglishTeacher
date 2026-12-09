"""Compares Whisper models (with and without context) on the learner's real voice.

1. Run the API with SAVE_AUDIO=true and have a call: each voice turn is kept in
   data/audio/<session>/ (WAV + manifest.jsonl).
2. `uv run --group speech python -m scripts.stt_eval refs` writes references.tsv in
   each session folder, prefilled with what the server transcribed. Fix the lines
   that are wrong (what you really said); put `?` as the text to skip a turn.
3. `uv run --group speech python -m scripts.stt_eval run` transcribes every turn
   with each configuration and prints word error rate and latency.

A configuration is a model name plus options: `+ctx` (what was said just before as
Whisper's prompt), `+verbatim` (a prompt in a disfluent learner style, so Whisper
keeps the learner's own words instead of tidying them), `+beam5` (beam search).

The decoding settings are the server's (WhisperSTT), so the numbers carry over.
Fillers (um, uh) and contractions are normalized before counting errors.
"""

import argparse
import gc
import re
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.config import Settings
from app.services.audio_log import read_manifest, read_wav
from app.ws.analysis import VERBATIM_PROMPT

DEFAULT_CONFIGS = [
    "small.en",
    "small.en+ctx",
    "distil-large-v3",
    "distil-large-v3+ctx",
    "large-v3-turbo",
    "large-v3-turbo+ctx",
]
REFERENCES = "references.tsv"
SKIP = "?"

_FILLERS = {"um", "umm", "uh", "uhh", "uhm", "hmm", "mm", "er", "erm", "ah", "eh"}
_CONTRACTIONS = {
    "i'm": "i am",
    "i've": "i have",
    "i'll": "i will",
    "i'd": "i would",
    "it's": "it is",
    "that's": "that is",
    "what's": "what is",
    "there's": "there is",
    "you're": "you are",
    "we're": "we are",
    "they're": "they are",
    "don't": "do not",
    "doesn't": "does not",
    "didn't": "did not",
    "isn't": "is not",
    "wasn't": "was not",
    "haven't": "have not",
    "can't": "can not",
    "cannot": "can not",
    "won't": "will not",
    "let's": "let us",
    "gonna": "going to",
    "wanna": "want to",
}
_WORD = re.compile(r"[a-z0-9']+")


def normalize(text: str) -> list[str]:
    text = text.lower().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    words: list[str] = []
    for word in _WORD.findall(text):
        word = word.strip("'")
        if not word or word in _FILLERS:
            continue
        words.extend(_CONTRACTIONS.get(word, word).split())
    return words


def word_errors(reference: list[str], hypothesis: list[str]) -> int:
    """Substitutions + insertions + deletions (word-level edit distance)."""
    previous = list(range(len(hypothesis) + 1))
    for i, ref_word in enumerate(reference, 1):
        current = [i]
        for j, hyp_word in enumerate(hypothesis, 1):
            cost = 0 if ref_word == hyp_word else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


@dataclass
class Clip:
    session: str
    file: str
    pcm: bytes
    context: str
    server_text: str
    reference: str


@dataclass
class Result:
    config: str
    errors: int = 0
    ref_words: int = 0
    wrong_clips: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    vram_mb: int | None = None
    texts: dict[tuple[str, str], str] = field(default_factory=dict)

    @property
    def wer(self) -> float:
        return self.errors / self.ref_words if self.ref_words else 0.0


def session_dirs(root: Path, only: list[str] | None) -> list[Path]:
    dirs = sorted(p for p in root.iterdir() if p.is_dir()) if root.exists() else []
    if only:
        dirs = [d for d in dirs if any(d.name.startswith(s) for s in only)]
    return dirs


def write_references(root: Path, only: list[str] | None) -> None:
    for d in session_dirs(root, only):
        records = read_manifest(d)
        target = d / REFERENCES
        if not records:
            continue
        if target.exists():
            print(f"{target} already exists, left as is")
            continue
        lines = [f"{r['file']}\t{r['text']}" for r in records]
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{target}: {len(lines)} turns. Fix the wrong lines; '{SKIP}' skips a turn.")


def load_clips(root: Path, only: list[str] | None) -> list[Clip]:
    clips: list[Clip] = []
    for d in session_dirs(root, only):
        refs_path = d / REFERENCES
        if not refs_path.exists():
            continue
        references = {}
        for line in refs_path.read_text(encoding="utf-8").splitlines():
            if "\t" in line:
                name, text = line.split("\t", 1)
                references[name.strip()] = text.strip()
        for record in read_manifest(d):
            reference = references.get(record["file"], SKIP)
            if reference == SKIP:
                continue
            clips.append(
                Clip(
                    session=d.name,
                    file=record["file"],
                    pcm=read_wav(d / record["file"]),
                    context=record.get("context", ""),
                    server_text=record["text"],
                    reference=reference,
                )
            )
    return clips


def gpu_memory_mb() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return int(out.split()[0])
    except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
        return None


def evaluate(clips: list[Clip], configs: list[str], settings: Settings) -> list[Result]:
    from app.providers.stt import WhisperSTT  # needs the speech group

    by_model: dict[str, list[str]] = {}
    for config in configs:
        model, *_options = config.split("+")
        by_model.setdefault(model, []).append(config)
    results: list[Result] = []
    for model, model_configs in by_model.items():
        print(f"loading {model}...", file=sys.stderr)
        before = gpu_memory_mb()
        loaded: dict[int, WhisperSTT] = {}
        for config in model_configs:
            options = set(config.split("+")[1:])
            unknown = options - {"ctx", "verbatim", "beam5"}
            if unknown:
                raise SystemExit(f"{config}: unknown options {sorted(unknown)}")
            beam = 5 if "beam5" in options else 1
            if beam not in loaded:
                loaded[beam] = WhisperSTT(
                    model, settings.whisper_device, settings.whisper_compute_type, beam_size=beam
                )
                loaded[beam].warm_up()
            stt = loaded[beam]
            after = gpu_memory_mb()
            result = Result(config)
            if before is not None and after is not None:
                result.vram_mb = after - before
            for clip in clips:
                prompt = " ".join(
                    p
                    for p in (
                        clip.context if "ctx" in options else "",
                        VERBATIM_PROMPT if "verbatim" in options else "",
                    )
                    if p
                )
                start = time.perf_counter()
                text = stt.transcribe_sync(clip.pcm, prompt).text
                result.latencies_ms.append((time.perf_counter() - start) * 1000)
                reference = normalize(clip.reference)
                errors = word_errors(reference, normalize(text))
                result.errors += errors
                result.ref_words += len(reference)
                result.wrong_clips += errors > 0
                result.texts[(clip.session, clip.file)] = text
            results.append(result)
        del stt, loaded
        gc.collect()
    return results


def report(clips: list[Clip], results: list[Result], verbose: bool) -> None:
    print(f"\n{len(clips)} turns, {sum(len(normalize(c.reference)) for c in clips)} words\n")
    print(f"| {'config':<22} | WER    | turns wrong | p50 ms | p95 ms | VRAM MB |")
    print(f"|{'-' * 24}|--------|-------------|--------|--------|---------|")
    for r in results:
        lat = sorted(r.latencies_ms)
        p95 = lat[min(len(lat) - 1, round(0.95 * (len(lat) - 1)))]
        vram = "-" if r.vram_mb is None else str(r.vram_mb)
        print(
            f"| {r.config:<22} | {r.wer:6.1%} | {r.wrong_clips:>4}/{len(clips):<6} "
            f"| {statistics.median(lat):6.0f} | {p95:6.0f} | {vram:>7} |"
        )
    if not verbose:
        return
    print()
    for clip in clips:
        key = (clip.session, clip.file)
        if all(normalize(r.texts[key]) == normalize(clip.reference) for r in results):
            continue
        print(f"{clip.session[:8]}/{clip.file}  said: {clip.reference}")
        for r in results:
            mark = "  " if normalize(r.texts[key]) == normalize(clip.reference) else "x "
            print(f"    {mark}{r.config:<22} {r.texts[key]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["refs", "run"])
    parser.add_argument("--sessions", nargs="*", help="session id prefixes (default: all)")
    parser.add_argument("--configs", nargs="*", default=DEFAULT_CONFIGS)
    parser.add_argument("-v", "--verbose", action="store_true", help="show each wrong turn")
    args = parser.parse_args()

    settings = Settings()
    root = Path(settings.audio_dir)
    if args.command == "refs":
        write_references(root, args.sessions)
        return 0
    clips = load_clips(root, args.sessions)
    if not clips:
        print(f"no turns with {REFERENCES} under {root}: run 'refs' first", file=sys.stderr)
        return 1
    report(clips, evaluate(clips, args.configs, settings), args.verbose)
    return 0


if __name__ == "__main__":
    sys.exit(main())
