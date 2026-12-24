"""Aria's voice: the Google provider, the local backup and the monthly character limit."""

import asyncio
import base64
import io
import json
import wave
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.audio import pcm16_to_float32
from app.main import create_app
from app.models import SpeechCall
from app.providers.google_tts import GAIN, GoogleTTS, GoogleTTSError
from app.services.container import build_container
from app.services.speaker import Speaker, month_start
from tests.fakes import FakeProvider, FakeSTT, FakeTTS, make_settings

VOICE = "en-US-Chirp3-HD-Leda"


def wav(rate: int = 24_000, silence: int = 0) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        quiet = np.zeros(silence, dtype="<i2")
        f.writeframes(np.concatenate([quiet, np.full(2400, 10_000, "<i2"), quiet]).tobytes())
    return out.getvalue()


def audio(rate: int = 24_000, silence: int = 0) -> httpx.Response:
    content = base64.b64encode(wav(rate, silence)).decode()
    return httpx.Response(200, json={"audioContent": content})


def google(
    handler: Callable[[httpx.Request], httpx.Response], speed: float = 1.0, timeout: float = 1.0
) -> GoogleTTS:
    return GoogleTTS("secret", VOICE, speed, timeout, transport=httpx.MockTransport(handler))


async def test_google_request_and_audio() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return audio()

    pcm = await google(handler).synthesize("Hi!", 0.9)
    samples = pcm16_to_float32(pcm)
    assert np.allclose(samples[1200:3600], 10_000 / 32768 * GAIN, atol=1e-3)
    [request] = requests
    assert request.headers["X-Goog-Api-Key"] == "secret" and "secret" not in str(request.url)
    assert json.loads(request.content) == {
        "input": {"text": "Hi!"},
        "voice": {"languageCode": "en-US", "name": VOICE},
        "audioConfig": {
            "audioEncoding": "LINEAR16",
            "sampleRateHertz": 24_000,
            "speakingRate": 0.9,
        },
    }


async def test_google_sentences_have_an_even_pause() -> None:
    """Whatever silence the API leaves around the speech: 0.05 s before, 0.45 s after."""
    for silence in (0, 2400, 16_800):
        pcm = await google(lambda _r, s=silence: audio(silence=s)).synthesize("Hi!")  # type: ignore[misc]
        voiced = np.flatnonzero(pcm16_to_float32(pcm))
        assert voiced[0] == 1200 and len(voiced) == 2400
        assert abs(len(pcm) / 2 - voiced[-1] - 10_800) <= 480  # within 20 ms


async def test_google_errors() -> None:
    with pytest.raises(GoogleTTSError, match="429"):
        await google(lambda _r: httpx.Response(429, text="quota")).synthesize("Hi!")
    with pytest.raises(GoogleTTSError, match="format"):
        await google(lambda _r: audio(rate=16_000)).synthesize("Hi!")


async def test_google_retries_a_closed_connection_once() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.RemoteProtocolError("Server disconnected")
        return audio()

    assert await google(handler).synthesize("Hi!")
    assert calls == 2


async def test_google_gives_up_after_the_timeout() -> None:
    async def slow(_request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return audio()

    tts = GoogleTTS("k", VOICE, 1.0, 0.05, transport=httpx.MockTransport(slow))
    with pytest.raises(TimeoutError):
        await tts.synthesize("Hi!")


class CloudTTS(FakeTTS):
    name = "google"
    voice = VOICE
    parallel = True


def speaker(
    main: FakeTTS, backup: FakeTTS, used: int = 0, limit: int = 100, cooldown_s: float = 30
) -> tuple[Speaker, list[SpeechCall]]:
    calls: list[SpeechCall] = []
    voice = Speaker(
        main,
        backup=backup,
        record=calls.append,
        chars_since=lambda _provider, _since: used,
        monthly_chars=limit,
        cooldown_s=cooldown_s,
    )
    return voice, calls


async def test_backup_speaks_when_the_main_voice_fails_and_for_a_while_after() -> None:
    main, backup = CloudTTS(fail_on="bus"), FakeTTS()
    voice, calls = speaker(main, backup)
    for text in ("Hello.", "The bus.", "Good."):
        assert await voice.synthesize(text, 0.9)
    assert main.spoken == ["Hello."]
    assert backup.spoken == ["The bus.", "Good."] and backup.speeds == [0.9, 0.9]
    assert [(c.provider, c.status, c.backup_reason) for c in calls] == [
        ("google", "ok", None),
        ("google", "error", None),
        ("fake-tts", "ok", "failed"),
        ("fake-tts", "ok", "cooldown"),
    ]


async def test_main_voice_comes_back_after_the_cooldown() -> None:
    main, backup = CloudTTS(fail_on="bus"), FakeTTS()
    voice, _ = speaker(main, backup, cooldown_s=0)
    await voice.synthesize("The bus.")
    await voice.synthesize("Good.")
    assert main.spoken == ["Good."]


async def test_backup_speaks_past_the_monthly_limit() -> None:
    main, backup = CloudTTS(), FakeTTS()
    voice, calls = speaker(main, backup, used=95, limit=100)
    await voice.synthesize("Good.")  # exactly 100
    await voice.synthesize("Great!")
    assert main.spoken == ["Good."] and backup.spoken == ["Great!"]
    assert calls[-1].backup_reason == "limit"


async def test_interrupted_sentences_count_as_sent() -> None:
    voice, calls = speaker(CloudTTS(delay=5), FakeTTS())
    task = asyncio.create_task(voice.synthesize("Hello."))
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert [(c.status, c.chars) for c in calls] == [("cancelled", 6)]


def test_month_start() -> None:
    now = datetime(2026, 12, 23, 21, 4, 5, 6, tzinfo=UTC)
    assert month_start(now) == datetime(2026, 12, 1, tzinfo=UTC)


def test_google_needs_a_key(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, tts_provider="google")
    with pytest.raises(ValueError, match="GOOGLE_TTS_API_KEY"):
        build_container(
            settings,
            provider_factory=lambda *a, **k: FakeProvider(["Hi!"]),
            speech=lambda _s: (FakeSTT(), FakeTTS()),
        )


def test_call_with_the_cloud_voice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole path: audio in order, calls recorded and shown in the metrics."""
    cloud = CloudTTS(fail_on="How")
    monkeypatch.setattr("app.services.container.GoogleTTS", lambda *_a: cloud)
    container = build_container(
        make_settings(tmp_path, tts_provider="google", google_tts_api_key="k"),
        provider_factory=lambda *a, **k: FakeProvider(["[happy] Hey! [curious] How are you?"]),
        speech=lambda _s: (FakeSTT(), FakeTTS()),
    )
    old = SpeechCall(provider="google", voice=VOICE, chars=700, total_ms=1, status="ok")
    old.created_at = datetime.now(UTC) - timedelta(days=40)
    container.store.add_speech_call(old)
    with TestClient(create_app(container)) as client:
        with client.websocket_connect("/ws/session") as ws:
            assert ws.receive_json()["type"] == "session.ready"
            ws.send_json({"type": "session.start"})
            frames = []
            while True:
                message = ws.receive()
                if message.get("bytes") is not None:
                    frames.append(message["bytes"][4])  # sentence index
                elif json.loads(message["text"])["type"] == "tutor.turn_end":
                    break
        body = client.get("/api/metrics").json()
    assert frames == [0, 1]
    voices = {v["provider"]: v for v in body["voices"]}
    assert voices["google"]["sentences"] == 1 and voices["google"]["errors"] == 1
    assert voices["fake-tts"]["as_backup"] == 1
    # The failed one counts; last month's doesn't.
    assert body["voice_chars"] == {"month": len("Hey!") + len("How are you?"), "limit": 900_000}
