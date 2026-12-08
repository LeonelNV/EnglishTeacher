"""Database models (SQLModel). Kept Postgres-compatible: no SQLite-only types."""

from datetime import UTC, datetime

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class Session(SQLModel, table=True):
    id: str = Field(primary_key=True)
    user_id: str = Field(default="local", index=True)
    started_at: datetime = Field(default_factory=utcnow)
    ended_at: datetime | None = None
    topic: str | None = None


class Turn(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    # Position within the session; also the `turn_id` used in the WebSocket protocol.
    idx: int
    role: str  # "user" | "assistant"
    # Assistant turns cut by barge-in keep only the sentences the learner heard.
    text: str
    interrupted: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class TurnMetrics(SQLModel, table=True):
    """Latency per assistant turn (ms).

    `end_to_first_audio_ms` is measured on the server: from receiving the learner's
    audio to sending the first audio frame. `client_end_to_audio_ms` is what the
    browser reports: from its end-of-speech event to the first sound playing.
    Both include `hold_ms` when the session waited for an unfinished turn.
    """

    turn_id: int = Field(foreign_key="turn.id", primary_key=True)
    stt_ms: float | None = None
    llm_first_token_ms: float | None = None
    llm_first_sentence_ms: float | None = None
    tts_first_audio_ms: float | None = None
    end_to_first_audio_ms: float | None = None
    client_end_to_audio_ms: float | None = None
    # Extra wait because the learner's turn sounded unfinished (included above).
    hold_ms: float | None = None


class LLMCall(SQLModel, table=True):
    """Every LLM request: provider, model, tokens, latency and estimated cost."""

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    session_id: str | None = Field(default=None, index=True)
    turn_idx: int | None = None
    purpose: str  # "tutor" | "history_summary" | "analyzer" | ...
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    usage_estimated: bool = False  # tokens estimated locally (stream cut before usage arrived)
    first_token_ms: float | None = None
    total_ms: float
    cost_usd: float = 0.0
    status: str  # "ok" | "error" | "cancelled"
    error: str | None = None
