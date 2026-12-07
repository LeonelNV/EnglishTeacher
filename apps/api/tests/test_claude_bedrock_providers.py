"""Anthropic and Bedrock providers against fake SDK clients (no network, no cost)."""

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from app.providers.llm import (
    AnthropicProvider,
    BedrockProvider,
    ChatMessage,
    build_provider,
    split_system,
)

CONVERSATION: list[ChatMessage] = [
    {"role": "system", "content": "You are Aria."},
    {"role": "user", "content": "[CALL_STARTED]"},
    {"role": "user", "content": "Hi!"},
    {"role": "assistant", "content": "[happy] Hello!"},
    {"role": "user", "content": "How are you?"},
]


class Reply(BaseModel):
    summary: str


def test_split_system_extracts_system_and_merges_same_role_turns() -> None:
    system, turns = split_system(
        [{"role": "system", "content": "A"}, *CONVERSATION[1:], {"role": "system", "content": "B"}]
    )
    assert system == "A\n\nB"
    assert turns == [
        {"role": "user", "content": "[CALL_STARTED]\n\nHi!"},
        {"role": "assistant", "content": "[happy] Hello!"},
        {"role": "user", "content": "How are you?"},
    ]


def test_split_system_does_not_mutate_input() -> None:
    messages: list[ChatMessage] = [
        {"role": "user", "content": "a"},
        {"role": "user", "content": "b"},
    ]
    split_system(messages)
    assert messages[0]["content"] == "a"


# --- anthropic ---


class FakeAnthropicStream:
    def __init__(self, texts: list[str], final: Any) -> None:
        self._texts = texts
        self._final = final
        self.exited = False

    async def __aenter__(self) -> "FakeAnthropicStream":
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.exited = True

    @property
    def text_stream(self) -> AsyncIterator[str]:
        async def gen() -> AsyncIterator[str]:
            for t in self._texts:
                yield t

        return gen()

    async def get_final_message(self) -> Any:
        return self._final


def anthropic_message(stop_reason: str = "end_turn", content: list[Any] | None = None) -> Any:
    return SimpleNamespace(
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=30, output_tokens=7),
        content=content or [],
    )


class FakeMessages:
    def __init__(self, stream: FakeAnthropicStream | None = None, result: Any = None) -> None:
        self._stream = stream
        self._result = result
        self.kwargs: dict[str, Any] = {}

    def stream(self, **kwargs: Any) -> FakeAnthropicStream:
        self.kwargs = kwargs
        assert self._stream is not None
        return self._stream

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return self._result


def anthropic_provider(messages: FakeMessages) -> AnthropicProvider:
    client: Any = SimpleNamespace(messages=messages)
    return AnthropicProvider(client=client)


async def test_anthropic_stream_builds_request_and_reads_usage() -> None:
    sdk_stream = FakeAnthropicStream(["[happy] I'm ", "great!"], anthropic_message())
    fake = FakeMessages(stream=sdk_stream)
    stream = anthropic_provider(fake).stream_chat(
        CONVERSATION, "claude-haiku-5-5", temperature=0.8, max_tokens=300, reasoning_effort=""
    )
    assert "".join([d async for d in stream]) == "[happy] I'm great!"
    assert stream.usage.input_tokens == 30
    assert stream.usage.output_tokens == 7
    assert sdk_stream.exited
    assert fake.kwargs["system"] == "You are Aria."
    assert fake.kwargs["max_tokens"] == 300
    assert fake.kwargs["messages"][0] == {"role": "user", "content": "[CALL_STARTED]\n\nHi!"}
    # Sampling parameters are rejected by current Claude models; empty effort = model default.
    assert "temperature" not in fake.kwargs
    assert "thinking" not in fake.kwargs
    assert "output_config" not in fake.kwargs


@pytest.mark.parametrize(
    ("effort", "expected"),
    [
        ("minimal", {"thinking": {"type": "disabled"}}),
        ("none", {"thinking": {"type": "disabled"}}),
        ("low", {"output_config": {"effort": "low"}}),
    ],
)
async def test_anthropic_reasoning_effort_mapping(effort: str, expected: dict[str, Any]) -> None:
    fake = FakeMessages(stream=FakeAnthropicStream(["ok"], anthropic_message()))
    stream = anthropic_provider(fake).stream_chat(
        CONVERSATION, "claude-haiku-5-5", reasoning_effort=effort
    )
    _ = [d async for d in stream]
    assert fake.kwargs["max_tokens"] == 400  # default when not configured
    for key, value in expected.items():
        assert fake.kwargs[key] == value


async def test_anthropic_complete_json_uses_structured_output() -> None:
    content = [SimpleNamespace(type="text", text='{"summary": "likes dogs"}')]
    fake = FakeMessages(result=anthropic_message(content=content))
    text, usage = await anthropic_provider(fake).complete_json(
        CONVERSATION, "claude-haiku-5-5", Reply, reasoning_effort="low"
    )
    assert Reply.model_validate_json(text).summary == "likes dogs"
    assert usage.output_tokens == 7
    output_config = fake.kwargs["output_config"]
    assert output_config["effort"] == "low"
    assert output_config["format"]["type"] == "json_schema"
    assert output_config["format"]["schema"]["additionalProperties"] is False


# --- bedrock ---


class FakeEventStream:
    def __init__(self, events: list[dict[str, Any]], gate: threading.Event | None = None) -> None:
        self._events = events
        self._gate = gate
        self.closed = threading.Event()

    def __iter__(self) -> Iterator[dict[str, Any]]:
        for i, event in enumerate(self._events):
            if self._gate is not None and i > 0:
                self._gate.wait(timeout=5)
            yield event

    def close(self) -> None:
        self.closed.set()


class FakeBedrock:
    def __init__(
        self,
        events: FakeEventStream | None = None,
        result: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._events = events
        self._result = result
        self._error = error
        self.kwargs: dict[str, Any] = {}

    def converse_stream(self, **kwargs: Any) -> dict[str, Any]:
        self.kwargs = kwargs
        if self._error is not None:
            raise self._error
        return {"stream": self._events}

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.kwargs = kwargs
        assert self._result is not None
        return self._result


def delta(text: str) -> dict[str, Any]:
    return {"contentBlockDelta": {"delta": {"text": text}, "contentBlockIndex": 0}}


BEDROCK_EVENTS = [
    {"messageStart": {"role": "assistant"}},
    delta("[happy] Hi "),
    delta("there!"),
    {"messageStop": {"stopReason": "end_turn"}},
    {"metadata": {"usage": {"inputTokens": 40, "outputTokens": 6}, "metrics": {}}},
]


async def test_bedrock_stream_builds_converse_request_for_nova() -> None:
    events = FakeEventStream(BEDROCK_EVENTS)
    fake = FakeBedrock(events)
    stream = BedrockProvider(client=fake).stream_chat(
        CONVERSATION,
        "us.amazon.nova-lite-v1:0",
        temperature=0.8,
        max_tokens=400,
        reasoning_effort="minimal",
    )
    assert "".join([d async for d in stream]) == "[happy] Hi there!"
    assert (stream.usage.input_tokens, stream.usage.output_tokens) == (40, 6)
    assert events.closed.is_set()
    assert fake.kwargs["modelId"] == "us.amazon.nova-lite-v1:0"
    assert fake.kwargs["system"] == [{"text": "You are Aria."}]
    assert fake.kwargs["messages"][0] == {
        "role": "user",
        "content": [{"text": "[CALL_STARTED]\n\nHi!"}],
    }
    assert fake.kwargs["inferenceConfig"] == {"maxTokens": 400, "temperature": 0.8}
    assert "additionalModelRequestFields" not in fake.kwargs


async def test_bedrock_claude_drops_temperature_and_maps_reasoning() -> None:
    fake = FakeBedrock(FakeEventStream(BEDROCK_EVENTS))
    stream = BedrockProvider(client=fake).stream_chat(
        CONVERSATION,
        "us.anthropic.claude-haiku-5-5",
        temperature=0.8,
        max_tokens=400,
        reasoning_effort="minimal",
    )
    _ = [d async for d in stream]
    assert fake.kwargs["inferenceConfig"] == {"maxTokens": 400}
    assert fake.kwargs["additionalModelRequestFields"] == {"thinking": {"type": "disabled"}}


async def test_bedrock_nova2_enables_reasoning_only_when_asked() -> None:
    fake = FakeBedrock(FakeEventStream(BEDROCK_EVENTS))
    stream = BedrockProvider(client=fake).stream_chat(
        CONVERSATION, "us.amazon.nova-2-lite-v1:0", reasoning_effort="low"
    )
    _ = [d async for d in stream]
    assert fake.kwargs["additionalModelRequestFields"] == {
        "reasoningConfig": {"type": "enabled", "maxReasoningEffort": "low"}
    }


async def test_bedrock_gpt_oss_maps_minimal_to_low() -> None:
    fake = FakeBedrock(FakeEventStream(BEDROCK_EVENTS))
    stream = BedrockProvider(client=fake).stream_chat(
        CONVERSATION, "openai.gpt-oss-20b-1:0", reasoning_effort="minimal"
    )
    _ = [d async for d in stream]
    assert fake.kwargs["additionalModelRequestFields"] == {"reasoning_effort": "low"}


async def test_bedrock_stream_raises_sdk_errors() -> None:
    fake = FakeBedrock(error=RuntimeError("AccessDeniedException"))
    stream = BedrockProvider(client=fake).stream_chat(CONVERSATION, "us.amazon.nova-lite-v1:0")
    with pytest.raises(RuntimeError, match="AccessDenied"):
        _ = [d async for d in stream]


async def test_bedrock_stream_stops_the_reader_thread_on_cancel() -> None:
    gate = threading.Event()
    events = FakeEventStream(BEDROCK_EVENTS, gate=gate)
    stream = BedrockProvider(client=FakeBedrock(events)).stream_chat(
        CONVERSATION, "us.amazon.nova-lite-v1:0"
    )

    async def consume() -> None:
        async for _ in stream:
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)  # the thread is now blocked waiting for the next event
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    gate.set()  # let the thread see the stop flag
    assert await asyncio.to_thread(events.closed.wait, 5)


async def test_bedrock_complete_json_forces_the_tool() -> None:
    result = {
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {"toolUse": {"toolUseId": "t1", "name": "respond", "input": {"summary": "x"}}}
                ],
            }
        },
        "usage": {"inputTokens": 50, "outputTokens": 9},
        "stopReason": "tool_use",
    }
    fake = FakeBedrock(result=result)
    text, usage = await BedrockProvider(client=fake).complete_json(
        CONVERSATION, "us.amazon.nova-lite-v1:0", Reply
    )
    assert json.loads(text) == {"summary": "x"}
    assert (usage.input_tokens, usage.output_tokens) == (50, 9)
    tool_config = fake.kwargs["toolConfig"]
    assert tool_config["toolChoice"] == {"tool": {"name": "respond"}}
    spec = tool_config["tools"][0]["toolSpec"]
    assert spec["inputSchema"]["json"]["required"] == ["summary"]


def test_build_provider_knows_every_kind(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Keep boto3 away from the developer's real ~/.aws config.
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    assert build_provider("anthropic", api_key="sk-test").name == "anthropic"
    bedrock = build_provider("bedrock", aws_region="us-east-1")
    assert bedrock.name == "bedrock"
    assert not bedrock.is_local
    with pytest.raises(ValueError, match="unknown"):
        build_provider("nope")
