"""Provider-agnostic LLM interface (PLAN_V1.md, section 7.1).

Services never call an SDK directly: they go through `LLMProvider`, usually
wrapped by `app.services.llm_client.LLMClient`, which adds cost tracking and the
budget guard.
"""

import asyncio
import contextlib
import json
import logging
import threading
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypedDict, TypeVar
from urllib.parse import urlparse

import boto3
from anthropic import AsyncAnthropic, transform_schema
from botocore.config import Config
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


def split_system(messages: Sequence[ChatMessage]) -> tuple[str, list[ChatMessage]]:
    """Separates system text and merges consecutive same-role turns.

    The Anthropic and Bedrock APIs take the system prompt apart and require user and
    assistant turns to alternate.
    """
    system: list[str] = []
    turns: list[ChatMessage] = []
    for message in messages:
        if message["role"] == "system":
            system.append(message["content"])
        elif turns and turns[-1]["role"] == message["role"]:
            turns[-1] = {
                "role": message["role"],
                "content": f"{turns[-1]['content']}\n\n{message['content']}",
            }
        else:
            turns.append({"role": message["role"], "content": message["content"]})
    return "\n\n".join(system), turns


# Effort values that mean "no reasoning" across providers.
_NO_REASONING = ("none", "minimal")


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


# --- anthropic: Claude API through the official SDK ---

_DEFAULT_MAX_TOKENS = 400


def _anthropic_params(opts: dict[str, Any]) -> dict[str, Any]:
    """Maps the shared options to the Messages API.

    temperature/top_p are dropped: current Claude models reject non-default sampling
    parameters. reasoning_effort "none"/"minimal" disables thinking; other values set
    the effort level; empty keeps the model default.
    """
    params: dict[str, Any] = {"max_tokens": int(opts.get("max_tokens") or _DEFAULT_MAX_TOKENS)}
    effort = opts.get("reasoning_effort") or ""
    if effort in _NO_REASONING:
        params["thinking"] = {"type": "disabled"}
    elif effort:
        params["output_config"] = {"effort": effort}
    return params


def _anthropic_request(
    messages: Sequence[ChatMessage], model: str, opts: dict[str, Any]
) -> dict[str, Any]:
    system, turns = split_system(messages)
    request: dict[str, Any] = {"model": model, "messages": turns, **_anthropic_params(opts)}
    if system:
        request["system"] = system
    return request


def _text_of(content: Sequence[Any]) -> str:
    return "".join(getattr(block, "text", "") for block in content if block.type == "text")


class _AnthropicChatStream:
    def __init__(self, client: AsyncAnthropic, request: dict[str, Any]) -> None:
        self._client = client
        self._request = request
        self.usage = TokenUsage()

    async def __aiter__(self) -> AsyncIterator[str]:
        stream_fn: Any = self._client.messages.stream
        got_text = False
        async with stream_fn(**self._request) as stream:
            async for text in stream.text_stream:
                if text:
                    got_text = True
                    yield text
            final = await stream.get_final_message()
        self.usage = TokenUsage(final.usage.input_tokens, final.usage.output_tokens)
        if final.stop_reason == "refusal" or not got_text:
            log.warning(
                "empty or refused completion",
                extra={"model": self._request["model"], "finish_reason": final.stop_reason},
            )


class AnthropicProvider:
    name = "anthropic"
    is_local = False

    def __init__(self, api_key: str = "", client: AsyncAnthropic | None = None) -> None:
        # An empty key lets the SDK find credentials itself (ANTHROPIC_API_KEY, `ant auth login`).
        self._client = client or AsyncAnthropic(api_key=api_key or None, timeout=60, max_retries=1)

    def stream_chat(self, messages: Sequence[ChatMessage], model: str, **opts: Any) -> ChatStream:
        return _AnthropicChatStream(self._client, _anthropic_request(messages, model, opts))

    async def complete_json(
        self, messages: Sequence[ChatMessage], model: str, schema: type[T], **opts: Any
    ) -> tuple[str, TokenUsage]:
        request = _anthropic_request(messages, model, opts)
        output_format = {"type": "json_schema", "schema": transform_schema(schema)}
        request["output_config"] = {**request.get("output_config", {}), "format": output_format}
        create: Any = self._client.messages.create
        response = await create(**request)
        if response.stop_reason == "refusal":
            log.warning("refused completion", extra={"model": model})
        usage = TokenUsage(response.usage.input_tokens, response.usage.output_tokens)
        return _text_of(response.content), usage


# --- bedrock: any Bedrock model through boto3 Converse / ConverseStream ---


def _is_claude(model: str) -> bool:
    return "anthropic." in model


def _bedrock_request(
    messages: Sequence[ChatMessage], model: str, opts: dict[str, Any]
) -> dict[str, Any]:
    system, turns = split_system(messages)
    request: dict[str, Any] = {
        "modelId": model,
        "messages": [{"role": t["role"], "content": [{"text": t["content"]}]} for t in turns],
    }
    if system:
        request["system"] = [{"text": system}]

    inference: dict[str, Any] = {}
    if opts.get("max_tokens"):
        inference["maxTokens"] = int(opts["max_tokens"])
    # Claude rejects non-default sampling parameters (see _anthropic_params).
    if not _is_claude(model):
        if opts.get("temperature") is not None:
            inference["temperature"] = float(opts["temperature"])
        if opts.get("top_p") is not None:
            inference["topP"] = float(opts["top_p"])
    if inference:
        request["inferenceConfig"] = inference

    effort = opts.get("reasoning_effort") or ""
    extra: dict[str, Any] = {}
    if _is_claude(model):
        extra = _anthropic_params({"reasoning_effort": effort})
        del extra["max_tokens"]
    elif "nova-2" in model and effort and effort not in _NO_REASONING:
        # Nova 2 reasons only when asked to; Nova 1 models have no reasoning.
        extra = {"reasoningConfig": {"type": "enabled", "maxReasoningEffort": effort}}
    elif "openai.gpt-oss" in model and effort:
        # gpt-oss always reasons; "low" is its lightest level.
        extra = {"reasoning_effort": "low" if effort in _NO_REASONING else effort}
    if extra:
        request["additionalModelRequestFields"] = extra
    return request


class _BedrockChatStream:
    """Runs boto3's blocking event stream in a thread and hands events to the event loop."""

    def __init__(self, client: Any, request: dict[str, Any]) -> None:
        self._client = client
        self._request = request
        self.usage = TokenUsage()

    async def __aiter__(self) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        stop = threading.Event()

        def put(kind: str, payload: Any) -> None:
            # The loop may be closed if the thread outlives the request.
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(queue.put_nowait, (kind, payload))

        def worker() -> None:
            try:
                response = self._client.converse_stream(**self._request)
                events = response["stream"]
                try:
                    for event in events:
                        if stop.is_set():
                            break
                        put("event", event)
                finally:
                    events.close()
                put("done", None)
            except Exception as exc:
                put("error", exc)

        threading.Thread(target=worker, name="bedrock-stream", daemon=True).start()
        got_text = False
        stop_reason: str | None = None
        try:
            while True:
                kind, payload = await queue.get()
                if kind == "done":
                    break
                if kind == "error":
                    raise payload
                if "contentBlockDelta" in payload:
                    text = payload["contentBlockDelta"].get("delta", {}).get("text")
                    if text:
                        got_text = True
                        yield text
                elif "messageStop" in payload:
                    stop_reason = payload["messageStop"].get("stopReason")
                elif "metadata" in payload:
                    usage = payload["metadata"].get("usage", {})
                    self.usage = TokenUsage(usage.get("inputTokens"), usage.get("outputTokens"))
        finally:
            # On cancellation or an early exit the thread stops at its next event.
            stop.set()
        if not got_text:
            log.warning(
                "empty completion",
                extra={"model": self._request["modelId"], "finish_reason": stop_reason},
            )


_JSON_TOOL = "respond"


class BedrockProvider:
    name = "bedrock"
    is_local = False

    def __init__(self, region: str = "", profile: str = "", client: Any = None) -> None:
        if client is None:
            # Credentials come from the environment: env vars, ~/.aws, `aws login`, SSO...
            session = boto3.Session(profile_name=profile or None, region_name=region or None)
            client = session.client(
                "bedrock-runtime",
                config=Config(
                    retries={"total_max_attempts": 2, "mode": "standard"},
                    connect_timeout=5,
                    read_timeout=60,
                ),
            )
        self._client = client

    def stream_chat(self, messages: Sequence[ChatMessage], model: str, **opts: Any) -> ChatStream:
        return _BedrockChatStream(self._client, _bedrock_request(messages, model, opts))

    async def complete_json(
        self, messages: Sequence[ChatMessage], model: str, schema: type[T], **opts: Any
    ) -> tuple[str, TokenUsage]:
        """Forces a single tool call whose input is the JSON object."""
        request = _bedrock_request(messages, model, opts)
        request["toolConfig"] = {
            "tools": [
                {
                    "toolSpec": {
                        "name": _JSON_TOOL,
                        "description": f"Return the {schema.__name__} object.",
                        "inputSchema": {"json": schema.model_json_schema()},
                    }
                }
            ],
            "toolChoice": {"tool": {"name": _JSON_TOOL}},
        }
        response = await asyncio.to_thread(self._client.converse, **request)
        raw_usage = response.get("usage", {})
        usage = TokenUsage(raw_usage.get("inputTokens"), raw_usage.get("outputTokens"))
        content = response.get("output", {}).get("message", {}).get("content", [])
        for block in content:
            if "toolUse" in block:
                return json.dumps(block["toolUse"].get("input", {})), usage
        return "".join(block.get("text", "") for block in content), usage


def build_provider(
    kind: str,
    *,
    base_url: str = "",
    api_key: str = "",
    aws_region: str = "",
    aws_profile: str = "",
) -> LLMProvider:
    if kind == "openai_compatible":
        return OpenAICompatibleProvider(base_url=base_url, api_key=api_key)
    if kind == "anthropic":
        return AnthropicProvider(api_key=api_key)
    if kind == "bedrock":
        return BedrockProvider(region=aws_region, profile=aws_profile)
    raise ValueError(f"unknown LLM provider '{kind}'")
