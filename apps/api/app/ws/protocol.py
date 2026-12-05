"""Client → server messages (PLAN_V1.md, section 6), validated with Pydantic."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

MAX_USER_TEXT = 1000


class SessionStart(BaseModel):
    type: Literal["session.start"]
    topic: Annotated[str | None, Field(max_length=200)] = None


class UserText(BaseModel):
    """Phase 1 only: typed text in place of transcribed speech."""

    type: Literal["user.text"]
    text: Annotated[str, Field(min_length=1, max_length=MAX_USER_TEXT)]


class UserSpeechStart(BaseModel):
    type: Literal["user.speech_start"]


class UserSpeechEnd(BaseModel):
    type: Literal["user.speech_end"]
    client_ts: float


class SessionEnd(BaseModel):
    type: Literal["session.end"]


ClientMessage = Annotated[
    SessionStart | UserText | UserSpeechStart | UserSpeechEnd | SessionEnd,
    Field(discriminator="type"),
]
client_message_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
