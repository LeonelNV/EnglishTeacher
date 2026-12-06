"""Provider-agnostic LLM interface (PLAN_V1.md, section 7.1).

Services never call an SDK directly: they go through `LLMProvider`, usually
wrapped by `app.services.llm_client.LLMClient`, which adds cost tracking and the
budget guard.
"""

import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypedDict, TypeVar
from urllib.parse import urlparse

from openai import AsyncOpenAI
from pydantic import BaseModel

Role = Literal["system", "user", "assistant"]
T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal", "ollama"}


class ChatMessage(TypedDict):
    role: Role
    content: str


@dataclass
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMError(Exception):
    """Any failure talking to an LLM provider."""


class ChatStream(Protocol):
    """Async iterator of text deltas; `usage` is filled in once the stream ends."""

    usage: TokenUsage

    def __aiter__(self) -> AsyncIterator[str]: ...


class LLMProvider(Protocol):
    name: str
    is_local: bool

    def stream_chat(
        self, messages: Sequence[ChatMessage], model: str, **opts: Any
    ) -> ChatStream: ...

    async def complete_json(
        self, messages: Sequence[ChatMessage], model: str, schema: type[T], **opts: Any
    ) -> tuple[str, TokenUsage]:
        """Requests JSON matching `schema`; returns the raw text (validated by the caller)."""
        ...


def is_local_url(base_url: str) -> bool:
    host = urlparse(base_url).hostname or ""
    return host in _LOCAL_HOSTS


# --- openai_compatible: OpenAI, Gemini, Ollama, Bedrock's Chat Completions endpoint ---

_PASSTHROUGH_OPTS = ("temperature", "max_tokens", "reasoning_effort", "top_p")


def _request_opts(opts: dict[str, Any]) -> dict[str, Any]:
    """Keeps known options and drops empty ones (e.g. reasoning_effort not configured)."""
    return {k: v for k, v in opts.items() if k in _PASSTHROUGH_OPTS and v not in (None, "")}


class _OpenAIChatStream:
    def __init__(
        self, client: AsyncOpenAI, messages: Sequence[ChatMessage], model: str, opts: dict[str, Any]
    ) -> None:
        self._client = client
        self._messages = list(messages)
        self._model = model
        self._opts = opts
        self.usage = TokenUsage()

    async def __aiter__(self) -> AsyncIterator[str]:
        # The SDK's overloads can't be matched with dynamic options; the call is still checked
        # at runtime by the SDK.
        create: Any = self._client.chat.completions.create
        stream = await create(
            model=self._model,
            messages=self._messages,
            stream=True,
            stream_options={"include_usage": True},
            **_request_opts(self._opts),
        )
        got_text = False
        finish_reason: str | None = None
        try:
            async for chunk in stream:
                if chunk.usage is not None:
                    self.usage = TokenUsage(
                        input_tokens=chunk.usage.prompt_tokens,
                        output_tokens=chunk.usage.completion_tokens,
                    )
                for choice in chunk.choices:
                    finish_reason = getattr(choice, "finish_reason", None) or finish_reason
                    if choice.delta.content:
                        got_text = True
                        yield choice.delta.content
        finally:
            await stream.close()
        if not got_text:
            log.warning(
                "empty completion", extra={"model": self._model, "finish_reason": finish_reason}
            )


class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(self, base_url: str, api_key: str, client: AsyncOpenAI | None = None) -> None:
        self.is_local = is_local_url(base_url)
        self._client = client or AsyncOpenAI(
            base_url=base_url or None,
            # Ollama ignores the key but the SDK requires one.
            api_key=api_key or "not-needed",
            timeout=60,
            max_retries=1,
        )

    def stream_chat(self, messages: Sequence[ChatMessage], model: str, **opts: Any) -> ChatStream:
        return _OpenAIChatStream(self._client, messages, model, opts)

    async def complete_json(
        self, messages: Sequence[ChatMessage], model: str, schema: type[T], **opts: Any
    ) -> tuple[str, TokenUsage]:
        create: Any = self._client.chat.completions.create
        response = await create(
            model=model,
            messages=list(messages),
            response_format={
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            },
            **_request_opts(opts),
        )
        usage = TokenUsage()
        if response.usage is not None:
            usage = TokenUsage(response.usage.prompt_tokens, response.usage.completion_tokens)
        text = (response.choices[0].message.content or "") if response.choices else ""
        return text, usage


def build_provider(kind: str, *, base_url: str = "", api_key: str = "") -> LLMProvider:
    if kind == "openai_compatible":
        return OpenAICompatibleProvider(base_url=base_url, api_key=api_key)
    # anthropic and bedrock arrive in phase 1b.
    raise ValueError(f"LLM provider '{kind}' is not implemented yet")
