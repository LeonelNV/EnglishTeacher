from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from app.providers.llm import OpenAICompatibleProvider, build_provider


class FakeSDKStream:
    def __init__(self, chunks: list[Any]) -> None:
        self._chunks = chunks
        self.closed = False

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._gen()

    async def _gen(self) -> AsyncIterator[Any]:
        for c in self._chunks:
            yield c

    async def close(self) -> None:
        self.closed = True


def chunk(content: str | None = None, usage: tuple[int, int] | None = None) -> Any:
    choices = [] if content is None else [SimpleNamespace(delta=SimpleNamespace(content=content))]
    u = SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1]) if usage else None
    return SimpleNamespace(choices=choices, usage=u)


class FakeCompletions:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return self.result


def make_provider(result: Any) -> tuple[OpenAICompatibleProvider, FakeCompletions]:
    completions = FakeCompletions(result)
    client: Any = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    provider = OpenAICompatibleProvider("http://localhost:11434/v1", "", client=client)
    return provider, completions


async def test_stream_yields_text_and_reads_usage_from_last_chunk() -> None:
    sdk_stream = FakeSDKStream(
        [chunk("[happy] Hi"), chunk(""), chunk(" there!"), chunk(usage=(12, 5))]
    )
    provider, completions = make_provider(sdk_stream)
    stream = provider.stream_chat(
        [{"role": "user", "content": "hi"}],
        "qwen3:4b-instruct",
        temperature=0.7,
        reasoning_effort="",  # empty = not configured, must not be sent
        unknown_option=1,
    )
    assert [d async for d in stream] == ["[happy] Hi", " there!"]
    assert (stream.usage.input_tokens, stream.usage.output_tokens) == (12, 5)
    assert sdk_stream.closed
    assert provider.is_local
    kw = completions.kwargs
    assert kw["stream"] is True and kw["stream_options"] == {"include_usage": True}
    assert kw["temperature"] == 0.7
    assert "reasoning_effort" not in kw and "unknown_option" not in kw


class Answer(BaseModel):
    value: int


async def test_complete_json_requests_the_schema() -> None:
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"value": 3}'))],
        usage=SimpleNamespace(prompt_tokens=7, completion_tokens=2),
    )
    provider, completions = make_provider(response)
    text, usage = await provider.complete_json([{"role": "user", "content": "q"}], "m", Answer)
    assert text == '{"value": 3}' and (usage.input_tokens, usage.output_tokens) == (7, 2)
    fmt = completions.kwargs["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["name"] == "Answer"


def test_build_provider() -> None:
    assert isinstance(build_provider("openai_compatible", api_key="k"), OpenAICompatibleProvider)
    with pytest.raises(ValueError, match="not implemented"):
        build_provider("bedrock")
