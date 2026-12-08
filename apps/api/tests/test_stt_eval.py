"""Word error counting used by scripts/stt_eval.py."""

from pathlib import Path

from app.services.audio_log import AudioLog
from scripts.stt_eval import REFERENCES, load_clips, normalize, word_errors, write_references


def test_normalize_drops_fillers_punctuation_and_expands_contractions() -> None:
    assert normalize("Um... I'm reading the Mistborn saga, you know?") == [
        "i",
        "am",
        "reading",
        "the",
        "mistborn",
        "saga",
        "you",
        "know",
    ]
    assert normalize("I can\N{RIGHT SINGLE QUOTATION MARK}t") == normalize("I cannot")


def test_word_errors() -> None:
    said = normalize("we played video games with my cousins")
    assert word_errors(said, said) == 0
    assert word_errors(said, normalize("we played video games with my Gossens")) == 1
    assert word_errors(said, normalize("we played games with my cousins")) == 1  # deletion
    assert word_errors(normalize("it was pretty chill"), normalize("it was spiritual")) == 2
    assert word_errors([], normalize("thank you")) == 2  # invented words count too


def test_references_round_trip(tmp_path: Path) -> None:
    log = AudioLog(tmp_path, "abc123")
    log.save(b"\x00\x00" * 160, {"text": "it was spiritual", "context": "How was it?"})
    log.save(b"\x00\x00" * 160, {"text": "hmm", "context": ""})
    write_references(tmp_path, None)
    refs = tmp_path / "abc123" / REFERENCES
    assert refs.read_text(encoding="utf-8") == "001.wav\tit was spiritual\n002.wav\thmm\n"

    refs.write_text("001.wav\tit was pretty chill\n002.wav\t?\n", encoding="utf-8")
    [clip] = load_clips(tmp_path, ["abc"])
    assert (clip.file, clip.reference, clip.context) == (
        "001.wav",
        "it was pretty chill",
        "How was it?",
    )
    assert clip.server_text == "it was spiritual"
