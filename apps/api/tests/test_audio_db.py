"""Audio frame helpers and the forward migration of existing SQLite databases."""

import sqlite3
from pathlib import Path

import numpy as np

from app.audio import (
    float32_to_pcm16,
    pack_audio_frame,
    pcm16_to_float32,
    resample,
    unpack_audio_frame,
)
from app.db import Store, make_engine
from app.models import TurnMetrics


def test_audio_frame_roundtrip() -> None:
    frame = pack_audio_frame(70_000, 3, b"\x01\x02\x03\x04")
    assert len(frame) == 8 + 4
    assert unpack_audio_frame(frame) == (70_000, 3, b"\x01\x02\x03\x04")


def test_pcm_conversion_clips_and_roundtrips() -> None:
    samples = np.array([0.0, 0.5, -0.5, 2.0, -2.0], dtype=np.float32)
    back = pcm16_to_float32(float32_to_pcm16(samples))
    assert np.allclose(back, [0.0, 0.5, -0.5, 1.0, -1.0], atol=1e-4)
    assert len(pcm16_to_float32(b"\x00\x00\x01")) == 1  # odd trailing byte ignored


def test_resample_changes_length_by_rate() -> None:
    samples = np.zeros(24_000, dtype=np.float32)
    assert len(resample(samples, 24_000, 16_000)) == 16_000
    assert resample(samples, 16_000, 16_000) is samples


def test_existing_database_gets_new_columns(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:  # schema as created by phase 1
        conn.executescript(
            """
            CREATE TABLE session (id VARCHAR PRIMARY KEY, user_id VARCHAR NOT NULL,
                started_at DATETIME NOT NULL, ended_at DATETIME, topic VARCHAR);
            CREATE TABLE turn (id INTEGER PRIMARY KEY, session_id VARCHAR NOT NULL,
                idx INTEGER NOT NULL, role VARCHAR NOT NULL, text VARCHAR NOT NULL,
                created_at DATETIME NOT NULL);
            CREATE TABLE turnmetrics (turn_id INTEGER PRIMARY KEY, stt_ms FLOAT,
                llm_first_token_ms FLOAT, llm_first_sentence_ms FLOAT,
                tts_first_audio_ms FLOAT, end_to_first_audio_ms FLOAT);
            INSERT INTO session VALUES ('s1', 'local', '2026-12-01', NULL, NULL);
            INSERT INTO turn VALUES (1, 's1', 0, 'assistant', 'Hi!', '2026-12-01');
            INSERT INTO turnmetrics (turn_id) VALUES (1);
            """
        )
    store = Store(make_engine(f"sqlite:///{path.as_posix()}"))
    [turn] = store.turns("s1")
    assert turn.interrupted is False  # old rows get the default
    store.update_turn(1, "", interrupted=True)
    store.set_client_latency(1, 900.0)
    metrics = store.turn_metrics(1)
    assert isinstance(metrics, TurnMetrics)
    assert metrics.client_end_to_audio_ms == 900.0
    assert store.turns("s1")[0].interrupted is True
    make_engine(f"sqlite:///{path.as_posix()}")  # idempotent
