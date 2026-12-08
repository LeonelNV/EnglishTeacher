"""Keeps the learner's audio of each voice turn on disk (SAVE_AUDIO=true).

Used to evaluate speech-to-text on the learner's real voice (scripts/stt_eval.py)
and, later, for pronunciation work. One folder per session: a WAV per turn and a
`manifest.jsonl` with what the server transcribed and the context it used. It stays
on this machine (`data/` is not in git).
"""

import json
import wave
from pathlib import Path
from typing import Any

from app.audio import STT_SAMPLE_RATE

MANIFEST = "manifest.jsonl"


class AudioLog:
    def __init__(self, root: Path, session_id: str) -> None:
        self.dir = root / session_id
        self._count = 0

    def save(self, pcm16: bytes, record: dict[str, Any]) -> str:
        """Writes one turn (blocking: call it in a thread). Returns the file name."""
        self.dir.mkdir(parents=True, exist_ok=True)
        self._count += 1
        name = f"{self._count:03d}.wav"
        with wave.open(str(self.dir / name), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(STT_SAMPLE_RATE)
            wav.writeframes(pcm16)
        with (self.dir / MANIFEST).open("a", encoding="utf-8") as f:
            f.write(json.dumps({"file": name, **record}, ensure_ascii=False) + "\n")
        return name


def read_wav(path: Path) -> bytes:
    """PCM16 frames of a WAV written by `AudioLog`."""
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (STT_SAMPLE_RATE, 1, 2):
            raise ValueError(f"{path}: expected 16 kHz mono PCM16")
        return wav.readframes(wav.getnframes())


def read_manifest(session_dir: Path) -> list[dict[str, Any]]:
    path = session_dir / MANIFEST
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]
