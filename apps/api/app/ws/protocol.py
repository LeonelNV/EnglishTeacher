"""Client → server messages (PLAN_V1.md, section 6), validated with Pydantic."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

MAX_USER_TEXT = 1000


class SessionStart(BaseModel):
    type: Literal["session.start"]
    topic: Annotated[str | None, Field(max_length=200)] = None
    # A benchmark or test run: it must not change the learner's profile.
    test: bool = False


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


ClientMessage = Annotated[
    SessionStart | UserText | UserSpeechStart | UserSpeechEnd | ClientMetrics | SessionEnd,
    Field(discriminator="type"),
]
client_message_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
