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
    # Benchmarks and end-to-end tests: analyzed like any call, but they never change
    # the learner's skill scores and the profile view leaves them out.
    is_test: bool = False
    # Where the browser opened the app: "pc" (localhost), "lan" (a local IP),
    # "tailnet" (Tailscale HTTPS name) or "other". None: sessions before v2.
    origin: str | None = None
    # Median WebSocket round trip measured with pings during the call (ms).
    rtt_ms: float | None = None
    # Learner answers analyzed so far (kept here so a resumed call counts them all).
    answers: int = 0
    # The tutor's rolling summary of older turns, so a resumed call keeps its memory.
    # `history_summarized_upto`: how many history entries the summary covers.
    history_summary: str | None = None
    history_summarized_upto: int = 0
    # "free" or "roleplay" (PLAN_V2.md, section 5); `scenario_id` for a roleplay.
    mode: str = "free"
    scenario_id: str | None = None
    # A roleplay's level (A2, B1, B2, C1). None: free talk, or a roleplay from before
    # levels existed (played at B1).
    level: str | None = None
    # Roleplay progress, so a resumed call keeps it: the goals met (comma-separated
    # ids, in the order they were met) and whether Aria already brought in a twist.
    goals_met: str = ""
    twist_used: bool = False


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


class SpeechCall(SQLModel, table=True):
    """Every sentence sent to a voice: which one, characters and time."""

    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=utcnow, index=True)
    session_id: str | None = Field(default=None, index=True)
    turn_idx: int | None = None
    provider: str  # "kokoro" | "google"
    voice: str
    chars: int
    total_ms: float
    status: str  # "ok" | "error" | "cancelled"
    error: str | None = None
    # Why the backup voice spoke: "failed" | "cooldown" | "limit"; None: the main voice.
    backup_reason: str | None = None


class ErrorRecord(SQLModel, table=True):
    """One error the analyzer found in a learner answer (PLAN_V1.md, section 8).

    `turn_id` is the answer's last user turn: an answer can span several fragments.
    """

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    turn_id: int = Field(foreign_key="turn.id", index=True)
    area: str
    skill: str = Field(index=True)
    original: str
    correction: str
    explanation_es: str
    severity: int
    created_at: datetime = Field(default_factory=utcnow)


class SkillState(SQLModel, table=True):
    """Current score of a skill for a user (PLAN_V1.md, section 10)."""

    user_id: str = Field(primary_key=True)
    skill: str = Field(primary_key=True)
    area: str
    score: float = 0.5
    n_observations: int = 0
    updated_at: datetime = Field(default_factory=utcnow)


class SkillObservation(SQLModel, table=True):
    """Every score update (an error or a correct use), so trends can be drawn later."""

    id: int | None = Field(default=None, primary_key=True)
    user_id: str = Field(index=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    turn_id: int = Field(foreign_key="turn.id")
    skill: str = Field(index=True)
    area: str
    correct: bool
    severity: int | None = None
    score_after: float
    created_at: datetime = Field(default_factory=utcnow)


class FluencyRecord(SQLModel, table=True):
    """Fluency of one learner answer (PLAN_V1.md, section 9) and the transcript the
    analysis used (the literal one, when available)."""

    turn_id: int = Field(foreign_key="turn.id", primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    words: int
    wpm: float | None = None  # without the long pauses
    long_pauses: int = 0
    avg_pause_ms: float | None = None
    fillers: int = 0
    fragments: int = 1
    speaking_ms: float = 0
    transcript: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class LessonSession(SQLModel, table=True):
    """A lesson call (PLAN_V2.md, section 6): what it teaches and how far it got, so a
    resumed call continues the lesson where it was."""

    id: int | None = Field(default=None, primary_key=True)
    session_id: str = Field(foreign_key="session.id", unique=True, index=True)
    # Comma-separated skill ids, in the order they are taught.
    target_skills: str
    # No data of the learner's own yet: built from typical errors of Spanish speakers.
    starter: bool = False
    # "warmup" | "explanation" | "practice" | "wrap_up"
    phase: str = "warmup"
    # JSON: when each phase started, in seconds since the lesson started.
    phase_timings: str = "{}"
    # JSON: the skills with their reason, score before and examples, and the lesson
    # plan (explanation and drills) once it is ready.
    details: str = "{}"
    # The drill in progress (0-based), its attempt (1 or 2) and the first-try result
    # of each drill done so far (comma-separated).
    drill_idx: int = 0
    attempt: int = 1
    first_results: str = ""
    # Set when the practice is over: the lesson moved the skills up a box (or back).
    passed: bool | None = None
    created_at: datetime = Field(default_factory=utcnow)


class DrillAttempt(SQLModel, table=True):
    """One spoken answer to a lesson drill and how the evaluator rated it."""

    id: int | None = Field(default=None, primary_key=True)
    lesson_id: int = Field(foreign_key="lessonsession.id", index=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    turn_id: int | None = Field(default=None, foreign_key="turn.id")
    skill: str = Field(index=True)
    drill_n: int  # 1-based position in the lesson
    drill_type: str  # "transform" | "use" | "fix"
    prompt: str  # what the learner saw on the drill card
    expected: str  # a model answer
    answer: str  # the literal transcript (or the typed text)
    result: str  # "correct" | "partially_correct" | "incorrect" | "not_an_attempt"
    uses_skill: bool = False
    feedback: str = ""  # spoken, in English
    feedback_es: str = ""
    attempt_n: int = 1
    created_at: datetime = Field(default_factory=utcnow)


class SkillReview(SQLModel, table=True):
    """Spaced review of a skill (Leitner, PLAN_V2.md, section 6.4): its box and when
    the next lesson on it is due."""

    user_id: str = Field(primary_key=True)
    skill: str = Field(primary_key=True)
    box: int = 1
    next_due: datetime
    # "passed" | "failed" (a lesson) | "call_error" (an error of it in a later call)
    last_result: str
    updated_at: datetime = Field(default_factory=utcnow)
