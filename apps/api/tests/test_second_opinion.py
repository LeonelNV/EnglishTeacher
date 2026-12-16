"""Second opinion: the analysis model transcribes again when small.en is unsure."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.stt import SecondOpinionSTT, Transcript, Word, lowest_word_probability
from app.services.container import build_container
from tests.fakes import FakeProvider, FakeSTT, FakeTTS, make_settings
from tests.test_voice_session import receive_until_turn_end, speak, start


class ScriptedSTT:
    """Returns one transcript with the given word confidences; counts its calls."""

    name = "scripted"

    def __init__(self, words: list[tuple[str, float]]) -> None:
        self.words = words
        self.calls = 0

    async def transcribe(self, pcm16: bytes, context: str = "") -> Transcript:
        self.calls += 1
        return Transcript(
            text=" ".join(w for w, _ in self.words),
            audio_ms=1000,
            words=[Word(w, 0, 0, p) for w, p in self.words],
        )


def transcript(*words: tuple[str, float]) -> Transcript:
    return Transcript("", 0, [Word(w, 0, 0, p) for w, p in words])


def test_the_lowest_probability_skips_fillers_and_punctuation() -> None:
    assert lowest_word_probability(transcript(("Um,", 0.1), ("...", 0.2), ("rock", 0.7))) == 0.7
    assert lowest_word_probability(transcript(("in", 0.9), ("Iraq.", 0.36))) == 0.36
    assert lowest_word_probability(transcript()) == 1.0


async def test_a_sure_transcript_is_kept() -> None:
    first = ScriptedSTT([("I", 0.99), ("like", 0.95), ("rock", 0.8)])
    second = ScriptedSTT([("never", 0.9)])
    stt = SecondOpinionSTT(first, second, below=0.4)

    result = await stt.transcribe(b"\0\0")

    assert result.text == "I like rock"
    assert result.first_pass is None
    assert second.calls == 0


async def test_an_unsure_word_makes_the_bigger_model_transcribe_again() -> None:
    first = ScriptedSTT([("I", 0.99), ("like", 0.95), ("in", 0.7), ("Iraq", 0.36)])
    second = ScriptedSTT([("I", 0.99), ("like", 0.95), ("indie", 0.8), ("rock", 0.9)])
    stt = SecondOpinionSTT(first, second, below=0.4)

    result = await stt.transcribe(b"\0\0")

    assert result.text == "I like indie rock"
    assert result.first_pass == "I like in Iraq"
    assert (first.calls, second.calls) == (1, 1)


def test_the_call_uses_the_second_text_and_the_audio_log_keeps_both(
    tmp_path: Path,
) -> None:
    from app.services.audio_log import read_manifest

    first = ScriptedSTT([("The", 0.9), ("Juarez", 0.2)])
    literal = FakeSTT(["The Jaguares"])
    container = build_container(
        make_settings(
            tmp_path,
            analysis_enabled=True,
            turn_hold_s=0,
            save_audio=True,
            audio_dir=str(tmp_path / "a"),
        ),
        provider_factory=lambda *a, **k: FakeProvider(default="[happy] Cool!"),
        speech=lambda _settings: (first, FakeTTS()),
        analysis_speech=lambda _settings: literal,
    )
    assert isinstance(container.stt, SecondOpinionSTT)  # on by default
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        speak(ws)
        receive_until_turn_end(ws)

    [record] = read_manifest(tmp_path / "a" / session_id)
    assert record["text"] == "The Jaguares"
    assert record["first_pass"] == "The Juarez"
    assert record["model"] == "large-v3-turbo"


def test_zero_turns_it_off(tmp_path: Path) -> None:
    container = build_container(
        make_settings(tmp_path, analysis_enabled=True, stt_second_opinion_below=0),
        provider_factory=lambda *a, **k: FakeProvider(),
        speech=lambda _settings: (FakeSTT(), FakeTTS()),
        analysis_speech=lambda _settings: FakeSTT(),
    )
    assert isinstance(container.stt, FakeSTT)
