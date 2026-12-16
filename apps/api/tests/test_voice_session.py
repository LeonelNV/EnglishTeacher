"""Voice turns over the WebSocket with fake STT/TTS: audio in, sentences + audio out,
barge-in, deferred replies and latency metrics."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from app.audio import unpack_audio_frame
from app.main import create_app
from app.services.container import Container, build_container
from tests.fakes import FakeProvider, FakeSTT, FakeTTS, make_settings

GREETING = "[happy] Hey! [curious] How are you?"
AUDIO = b"\x00\x01" * 1600  # 0.1 s of 16 kHz PCM16


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider(default=GREETING)


@pytest.fixture
def stt() -> FakeSTT:
    return FakeSTT()


@pytest.fixture
def tts() -> FakeTTS:
    return FakeTTS()


@pytest.fixture
def container(tmp_path: Path, provider: FakeProvider, stt: FakeSTT, tts: FakeTTS) -> Container:
    return build_container(
        make_settings(tmp_path),
        provider_factory=lambda *a, **k: provider,
        speech=lambda _settings: (stt, tts),
    )


@pytest.fixture
def client(container: Container) -> Iterator[TestClient]:
    with TestClient(create_app(container)) as c:
        yield c


Event = tuple[str, Any]  # ("json", message) or ("audio", (turn_id, idx, pcm))


def receive(ws: WebSocketTestSession) -> Event:
    message = ws.receive()
    if message.get("bytes") is not None:
        return "audio", unpack_audio_frame(message["bytes"])
    return "json", json.loads(message["text"])


def receive_until_turn_end(ws: WebSocketTestSession) -> list[Event]:
    events: list[Event] = []
    while True:
        event = receive(ws)
        events.append(event)
        if event[0] == "json" and event[1]["type"] == "tutor.turn_end":
            return events


def start(ws: WebSocketTestSession) -> tuple[str, list[Event]]:
    ready = ws.receive_json()
    ws.send_json({"type": "session.start"})
    return ready["session_id"], receive_until_turn_end(ws)


def wait_closed(ws: WebSocketTestSession) -> int:
    """Skips frames until the server closes the socket; returns the close code."""
    while True:
        message = ws.receive()
        if message["type"] == "websocket.close":
            code: int = message["code"]
            return code


def speak(ws: WebSocketTestSession, audio: bytes = AUDIO) -> None:
    ws.send_json({"type": "user.speech_start"})
    ws.send_bytes(audio)
    ws.send_json({"type": "user.speech_end", "client_ts": 0})


def test_ready_announces_audio_formats(client: TestClient) -> None:
    with client.websocket_connect("/ws/session") as ws:
        ready = ws.receive_json()
    assert ready["audio"] == {
        "input": True,
        "output": True,
        "input_sample_rate": 16000,
        "output_sample_rate": 24000,
    }


def test_voice_turn_transcribes_and_streams_sentences_with_audio(
    client: TestClient, container: Container, stt: FakeSTT, tts: FakeTTS
) -> None:
    with client.websocket_connect("/ws/session") as ws:
        session_id, greeting = start(ws)
        # The greeting is spoken too, and each sentence's JSON comes before its audio.
        order = [("text", e["idx"]) if k == "json" else ("audio", e[1]) for k, e in greeting[:-1]]
        assert sorted(order) == [("audio", 0), ("audio", 1), ("text", 0), ("text", 1)]
        for idx in (0, 1):
            assert order.index(("text", idx)) < order.index(("audio", idx))

        speak(ws)
        events = receive_until_turn_end(ws)

    assert events[0] == ("json", {"type": "transcript.user", "turn_id": 1, "text": stt_text()})
    sentences = [e for k, e in events if k == "json" and e["type"] == "tutor.sentence"]
    audio = [e for k, e in events if k == "audio"]
    assert [s["idx"] for s in sentences] == [0, 1]
    assert [(turn, idx) for turn, idx, _ in audio] == [(2, 0), (2, 1)]
    assert audio[0][2] == b"\x01\x00" * len("Hey!")
    assert stt.received == [len(AUDIO)]
    assert tts.spoken == ["Hey!", "How are you?", "Hey!", "How are you?"]

    turns = container.store.turns(session_id)
    assert [(t.idx, t.role) for t in turns] == [(0, "assistant"), (1, "user"), (2, "assistant")]
    assert turns[1].text == stt_text()
    metrics = container.store.turn_metrics(turns[2].id or 0)
    assert metrics is not None
    assert metrics.stt_ms is not None
    assert metrics.tts_first_audio_ms is not None
    assert metrics.end_to_first_audio_ms is not None
    assert metrics.end_to_first_audio_ms >= metrics.stt_ms


def stt_text() -> str:
    return "I goed to the lake."


def test_client_metrics_are_stored(client: TestClient, container: Container) -> None:
    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        ws.send_json({"type": "client.metrics", "turn_id": 0, "end_to_audio_ms": 812.5})
        ws.send_json({"type": "client.metrics", "turn_id": 99, "end_to_audio_ms": 1})  # unknown
        ws.send_json({"type": "session.end"})
        # The server stores the latency on a worker thread: once it has closed the
        # socket, that write is done (leaving earlier made the test flaky).
        wait_closed(ws)
    greeting_turn = container.store.turns(session_id)[0]
    metrics = container.store.turn_metrics(greeting_turn.id or 0)
    assert metrics is not None
    assert metrics.client_end_to_audio_ms == 812.5


def test_barge_in_while_generating_keeps_only_heard_sentences(
    client: TestClient, container: Container, provider: FakeProvider
) -> None:
    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        provider.default = "[happy] One. [curious] Two two two. [neutral] Three three three three."
        provider.delay = 0.03
        speak(ws)
        assert receive(ws)[1]["type"] == "transcript.user"
        # Wait for the first sentence's audio, then interrupt while it "plays".
        while receive(ws)[0] != "audio":
            pass
        ws.send_json({"type": "user.speech_start", "turn_id": 2, "played_idx": 0})
        receive_until_turn_end(ws)

        provider.default = "[happy] Sure."
        provider.delay = 0
        ws.send_json({"type": "user.text", "text": "Sorry, go on."})
        receive_until_turn_end(ws)

    reply = container.store.turns(session_id)[2]
    assert (reply.text, reply.interrupted) == ("One.", True)
    # The next prompt only contains what the learner heard.
    assert provider.calls[-1][-2] == {"role": "assistant", "content": "[happy] One."}


def test_barge_in_after_turn_end_updates_the_stored_turn(
    client: TestClient, container: Container, provider: FakeProvider
) -> None:
    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        # The client was still playing the greeting and nothing of it had sounded yet.
        ws.send_json({"type": "user.speech_start", "turn_id": 0, "played_idx": None})
        ws.send_bytes(AUDIO)
        ws.send_json({"type": "user.speech_end", "client_ts": 0})
        receive_until_turn_end(ws)

    greeting = container.store.turns(session_id)[0]
    assert (greeting.text, greeting.interrupted) == ("", True)
    # The unheard greeting is gone from the history: the prompt starts with the learner.
    roles = [m["role"] for m in provider.calls[-1]]
    assert roles == ["system", "user"]


def test_learner_pause_defers_the_reply_until_they_finish(
    client: TestClient, container: Container, provider: FakeProvider, stt: FakeSTT
) -> None:
    stt.texts = ["Last weekend I went to the...", "...lake with my dog."]
    stt.delay = 0.2
    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        calls_before = len(provider.calls)
        speak(ws)
        speak(ws)  # starts talking again while the first part is still being transcribed
        first = receive(ws)
        second = receive(ws)
        events = receive_until_turn_end(ws)

    assert first[1]["text"] == "Last weekend I went to the..."
    assert second[1]["text"] == "...lake with my dog."
    assert len(provider.calls) == calls_before + 1  # one reply for both parts
    last_prompt = provider.calls[-1]
    assert [m["content"] for m in last_prompt[-2:]] == [
        "Last weekend I went to the...",
        "...lake with my dog.",
    ]
    assert any(k == "json" and e["type"] == "tutor.sentence" for k, e in events)
    assert [t.role for t in container.store.turns(session_id)][-3:] == [
        "user",
        "user",
        "assistant",
    ]


def test_unintelligible_audio_returns_empty_transcript(client: TestClient, stt: FakeSTT) -> None:
    stt.texts = [""]
    with client.websocket_connect("/ws/session") as ws:
        start(ws)
        speak(ws)
        assert ws.receive_json() == {"type": "transcript.user", "turn_id": None, "text": ""}


def test_tts_failure_skips_that_audio_only(client: TestClient, tts: FakeTTS) -> None:
    tts.fail_on = "How"
    with client.websocket_connect("/ws/session") as ws:
        _, greeting = start(ws)
    audio = [e[:2] for k, e in greeting if k == "audio"]
    assert audio == [(0, 0)]
    assert greeting[-1] == ("json", {"type": "tutor.turn_end", "turn_id": 0})


def test_audio_errors(client: TestClient) -> None:
    with client.websocket_connect("/ws/session") as ws:
        start(ws)
        ws.send_json({"type": "user.speech_end", "client_ts": 0})
        assert ws.receive_json()["message"] == "no audio received for this turn"
        ws.send_json({"type": "user.speech_start"})
        ws.send_bytes(b"\x00" * (90 * 16000 * 2 + 2))
        assert "too long" in ws.receive_json()["message"]
        ws.send_json({"type": "user.speech_end", "client_ts": 0})
        ws.send_json({"type": "user.speech_start", "turn_id": -1})
        assert ws.receive_json()["type"] == "error"


def test_voice_disabled(tmp_path: Path, provider: FakeProvider) -> None:
    container = build_container(make_settings(tmp_path), provider_factory=lambda *a, **k: provider)
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        ready = ws.receive_json()
        assert ready["audio"]["input"] is False
        ws.send_json({"type": "session.start"})
        greeting = [ws.receive_json() for _ in range(3)]
        assert greeting[-1]["type"] == "tutor.turn_end"  # text only, no audio frames
        speak(ws)
        assert "disabled" in ws.receive_json()["message"]


def test_barge_in_before_any_sentence_arrived_drops_the_whole_reply(
    client: TestClient, container: Container, provider: FakeProvider
) -> None:
    with client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        provider.default = "[happy] One. [curious] Two."
        provider.delay = 0.05
        speak(ws)
        assert receive(ws)[1]["type"] == "transcript.user"
        ws.send_json({"type": "user.speech_start"})  # no turn_id: nothing received yet
        receive_until_turn_end(ws)

    # Depending on timing the reply was cut before or after its first sentence: either
    # way nothing of it was heard, so nothing of it is kept.
    reply_turns = [t for t in container.store.turns(session_id) if t.idx == 2]
    assert all((t.text, t.interrupted) == ("", True) for t in reply_turns)


def hold_client(
    tmp_path: Path, provider: FakeProvider, stt: FakeSTT, hold_s: float, **settings: Any
) -> TestClient:
    container = build_container(
        make_settings(tmp_path, turn_hold_s=hold_s, **settings),
        provider_factory=lambda *a, **k: provider,
        speech=lambda _settings: (stt, FakeTTS()),
    )
    return TestClient(create_app(container))


def test_unfinished_turn_waits_then_answers_if_the_learner_stays_silent(
    tmp_path: Path, provider: FakeProvider, stt: FakeSTT
) -> None:
    stt.texts = ["So right now I'm reading..."]
    with hold_client(tmp_path, provider, stt, hold_s=0.3) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        with client.websocket_connect("/ws/session") as ws:
            session_id, _ = start(ws)
            calls_before = len(provider.calls)
            speak(ws)
            assert receive(ws)[1]["text"] == "So right now I'm reading..."
            events = receive_until_turn_end(ws)

    assert len(provider.calls) == calls_before + 1
    assert any(k == "json" and e["type"] == "tutor.sentence" for k, e in events)
    turns = container.store.turns(session_id)
    metrics = container.store.turn_metrics(turns[-1].id or 0)
    assert metrics is not None and metrics.hold_ms is not None
    assert 150 < metrics.hold_ms < 400
    assert (metrics.end_to_first_audio_ms or 0) >= 300


def test_learner_going_on_after_an_unfinished_turn_gets_one_reply(
    tmp_path: Path, provider: FakeProvider, stt: FakeSTT
) -> None:
    stt.texts = ["Well, right now I'm...", "Uh...", "reading Mistborn."]
    with hold_client(tmp_path, provider, stt, hold_s=0.5) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        with client.websocket_connect("/ws/session") as ws:
            session_id, _ = start(ws)
            calls_before = len(provider.calls)
            for _ in range(3):
                speak(ws)
                # The transcript arrives, the hold starts; the learner goes on inside it.
                assert receive(ws)[1]["type"] == "transcript.user"
            events = receive_until_turn_end(ws)

    assert len(provider.calls) == calls_before + 1
    assert [m["content"] for m in provider.calls[-1][-3:]] == [
        "Well, right now I'm...",
        "Uh...",
        "reading Mistborn.",
    ]
    assert any(k == "json" and e["type"] == "tutor.sentence" for k, e in events)
    turns = container.store.turns(session_id)
    assert [t.role for t in turns][-4:] == ["user", "user", "user", "assistant"]
    metrics = container.store.turn_metrics(turns[-1].id or 0)
    assert metrics is not None and metrics.hold_ms is None  # the last part sounded finished


def test_hold_disabled_answers_right_away(
    tmp_path: Path, provider: FakeProvider, stt: FakeSTT
) -> None:
    stt.texts = ["Um..."]
    with (
        hold_client(tmp_path, provider, stt, hold_s=0) as client,
        client.websocket_connect("/ws/session") as ws,
    ):
        start(ws)
        speak(ws)
        receive(ws)
        events = receive_until_turn_end(ws)
    assert any(k == "json" and e["type"] == "tutor.sentence" for k, e in events)


def test_stt_gets_what_was_said_just_before(
    tmp_path: Path, provider: FakeProvider, stt: FakeSTT
) -> None:
    # Aria's greeting, then the learner's earlier fragment of the same answer.
    stt.texts = ["Well, right now I'm...", "reading Mistborn."]
    with (
        hold_client(tmp_path, provider, stt, hold_s=0.5, whisper_context=True) as client,
        client.websocket_connect("/ws/session") as ws,
    ):
        start(ws)
        speak(ws)
        receive(ws)
        speak(ws)
        receive_until_turn_end(ws)
        speak(ws)  # next answer: the context starts over from Aria's new reply
        receive_until_turn_end(ws)
    assert stt.contexts == [
        "Hey! How are you?",
        "Hey! How are you? Well, right now I'm...",
        "Hey! How are you?",
    ]


def test_stt_context_only_has_what_the_learner_heard(
    tmp_path: Path, provider: FakeProvider, stt: FakeSTT
) -> None:
    with (
        hold_client(tmp_path, provider, stt, hold_s=0, whisper_context=True) as client,
        client.websocket_connect("/ws/session") as ws,
    ):
        ready = ws.receive_json()
        assert ready["type"] == "session.ready"
        ws.send_json({"type": "session.start"})
        receive_until_turn_end(ws)
        # Interrupted after hearing the first sentence of the greeting.
        ws.send_json({"type": "user.speech_start", "turn_id": 0, "played_idx": 0})
        ws.send_bytes(AUDIO)
        ws.send_json({"type": "user.speech_end", "client_ts": 0})
        receive_until_turn_end(ws)
    assert stt.contexts == ["Hey!"]


def test_stt_context_is_off_by_default(client: TestClient, stt: FakeSTT) -> None:
    with client.websocket_connect("/ws/session") as ws:
        start(ws)
        speak(ws)
        receive_until_turn_end(ws)
    assert stt.contexts == [""]


def test_saved_audio_keeps_the_context_even_when_whisper_does_not_use_it(
    tmp_path: Path, provider: FakeProvider
) -> None:
    from app.services.audio_log import read_manifest

    stt = FakeSTT()
    container = build_container(
        make_settings(
            tmp_path, whisper_context=False, save_audio=True, audio_dir=str(tmp_path / "a")
        ),
        provider_factory=lambda *a, **k: provider,
        speech=lambda _settings: (stt, FakeTTS()),
    )
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        speak(ws)
        receive_until_turn_end(ws)
    [record] = read_manifest(tmp_path / "a" / session_id)
    assert stt.contexts == [""]
    assert (record["context"], record["context_used"]) == ("Hey! How are you?", False)


def test_save_audio_keeps_each_turn_with_its_transcript(
    tmp_path: Path, provider: FakeProvider
) -> None:
    from app.services.audio_log import read_manifest, read_wav

    stt = FakeSTT(["I went to the lake."])
    audio_dir = tmp_path / "audio"
    container = build_container(
        make_settings(tmp_path, save_audio=True, audio_dir=str(audio_dir), whisper_context=True),
        provider_factory=lambda *a, **k: provider,
        speech=lambda _settings: (stt, FakeTTS()),
    )
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        session_id, _ = start(ws)
        speak(ws)
        receive_until_turn_end(ws)

    session_dir = audio_dir / session_id
    [record] = read_manifest(session_dir)
    assert record["file"] == "001.wav"
    assert record["text"] == "I went to the lake."
    assert record["context"] == "Hey! How are you?"
    assert read_wav(session_dir / "001.wav") == AUDIO


def test_audio_is_not_saved_by_default(client: TestClient, tmp_path: Path) -> None:
    with client.websocket_connect("/ws/session") as ws:
        start(ws)
        speak(ws)
        receive_until_turn_end(ws)
    assert not list(tmp_path.rglob("*.wav"))
