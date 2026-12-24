"""Client → server messages (PLAN_V1.md, section 6), validated with Pydantic."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

from app.services.scenarios import Level

MAX_USER_TEXT = 1000


Origin = Literal["pc", "lan", "tailnet", "other"]
Mode = Literal["free", "roleplay", "lesson"]


class SessionStart(BaseModel):
    """Starts the call. When the socket was opened with `?resume=<session_id>`, the
    call continues instead: mode, topic, scenario and `test` come from the stored
    session."""

    type: Literal["session.start"]
    # "free": talk about `topic` (or anything); "roleplay": act out `scenario_id`;
    # "lesson": a lesson on the learner's weakest skills (the server picks them).
    mode: Mode = "free"
    topic: Annotated[str | None, Field(max_length=200)] = None
    scenario_id: Annotated[str | None, Field(max_length=64)] = None
    # The roleplay's level (app/levels.yaml); B1 if not given.
    level: Level | None = None
    # A benchmark or test run: it must not change the learner's profile.
    test: bool = False
    # Where the browser opened the app (latency by origin in the metrics).
    origin: Origin | None = None
    # False: don't have Aria speak first (a paused call continued only to hang up).
    reply: bool = True


class UserText(BaseModel):
    """Typed text in place of transcribed speech (debugging, or voice disabled)."""

    type: Literal["user.text"]
    text: Annotated[str, Field(min_length=1, max_length=MAX_USER_TEXT)]


class UserSpeechStart(BaseModel):
    """The browser VAD confirmed speech. While the tutor is answering this is barge-in:
    `turn_id` is the interrupted reply and `played_idx` the last sentence whose audio
    started playing (None: none did). Unheard sentences are dropped from the history."""

    type: Literal["user.speech_start"]
    turn_id: Annotated[int | None, Field(ge=0)] = None
    played_idx: Annotated[int | None, Field(ge=0)] = None


class UserSpeechEnd(BaseModel):
    type: Literal["user.speech_end"]
    client_ts: float


class ClientMetrics(BaseModel):
    """Latency seen by the browser: end of the learner's speech to first tutor audio."""

    type: Literal["client.metrics"]
    turn_id: Annotated[int, Field(ge=0)]
    end_to_audio_ms: Annotated[float, Field(ge=0, le=120_000)]


class SessionEnd(BaseModel):
    type: Literal["session.end"]


class SessionPause(BaseModel):
    """The app went to the background (phone locked): the call stops for now and can be
    continued with `?resume=`. Like barge-in, it says how much of the reply in progress
    was heard, so the unheard part is dropped."""

    type: Literal["session.pause"]
    turn_id: Annotated[int | None, Field(ge=0)] = None
    played_idx: Annotated[int | None, Field(ge=0)] = None


class LessonSkipWarmup(BaseModel):
    """Lesson: go straight to the explanation. Like barge-in, it says how much of the
    reply in progress was heard."""

    type: Literal["lesson.skip_warmup"]
    turn_id: Annotated[int | None, Field(ge=0)] = None
    played_idx: Annotated[int | None, Field(ge=0)] = None


class LessonRepeat(BaseModel):
    """Lesson: say the current exercise again. Only while nobody is talking."""

    type: Literal["lesson.repeat"]


class Pong(BaseModel):
    """Answer to the server's `ping` (network round trip)."""

    type: Literal["pong"]
    id: Annotated[int, Field(ge=0)]


ClientMessage = Annotated[
    SessionStart
    | UserText
    | UserSpeechStart
    | UserSpeechEnd
    | ClientMetrics
    | SessionEnd
    | SessionPause
    | LessonSkipWarmup
    | LessonRepeat
    | Pong,
    Field(discriminator="type"),
]
client_message_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
