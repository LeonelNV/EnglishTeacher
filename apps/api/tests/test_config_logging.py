import json
import logging

import pytest

from app.config import Settings
from app.logging_config import JsonFormatter, session_id_var, turn_id_var


def test_settings_defaults_and_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TUTOR_PROVIDER", "anthropic")
    monkeypatch.setenv("HISTORY_TURNS", "5")
    monkeypatch.setenv("SAVE_AUDIO", "false")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.tutor_provider == "anthropic"
    assert settings.history_turns == 5
    assert settings.save_audio is False
    assert settings.whisper_model == "small.en"
    assert settings.profile_alpha == pytest.approx(0.15)


def test_settings_rejects_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TUTOR_PROVIDER", "nope")
    with pytest.raises(ValueError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_json_formatter_includes_context_and_extra() -> None:
    record = logging.makeLogRecord(
        {"name": "t", "levelname": "INFO", "msg": "hello %s", "args": ("x",), "stt_ms": 120}
    )
    s_token = session_id_var.set("abc")
    t_token = turn_id_var.set(3)
    try:
        out = json.loads(JsonFormatter().format(record))
    finally:
        session_id_var.reset(s_token)
        turn_id_var.reset(t_token)
    assert out["msg"] == "hello x"
    assert out["session_id"] == "abc"
    assert out["turn_id"] == 3
    assert out["stt_ms"] == 120
