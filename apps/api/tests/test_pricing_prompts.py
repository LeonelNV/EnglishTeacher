import re
from pathlib import Path

import pytest

from app.emotions import Emotion
from app.providers.llm import TokenUsage, is_local_url
from app.services.pricing import FREE, PricingError, load_pricing, resolve_price
from app.services.prompts import render


def test_pricing_file_loads_and_resolves() -> None:
    table = load_pricing()
    price = resolve_price("models/gemini-3.1-flash-lite", is_local=False, table=table)
    assert price.cost(TokenUsage(1_000_000, 1_000_000)) == pytest.approx(0.25 + 1.50)
    assert resolve_price("anything", is_local=True, table=table) is FREE
    with pytest.raises(PricingError, match=r"pricing.toml"):
        resolve_price("unknown-model", is_local=False, table=table)


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://localhost:11434/v1", True),
        ("http://host.docker.internal:11434/v1", True),
        ("https://generativelanguage.googleapis.com/v1beta/openai/", False),
        ("", False),
    ],
)
def test_is_local_url(url: str, local: bool) -> None:
    assert is_local_url(url) is local


def test_render_fails_on_missing_or_unused_values() -> None:
    assert render("Hi {{NAME}}!", NAME="Aria") == "Hi Aria!"
    with pytest.raises(KeyError, match="missing"):
        render("Hi {{NAME}}!")
    with pytest.raises(KeyError, match="unused"):
        render("Hi!", NAME="Aria")


def test_emotions_match_the_frontend() -> None:
    ts_file = Path(__file__).resolve().parents[2] / "web" / "src" / "avatar" / "emotions.ts"
    source = ts_file.read_text(encoding="utf-8")
    block = re.search(r"EMOTIONS = \[(.*?)\]", source, re.S)
    assert block, "EMOTIONS array not found in emotions.ts"
    assert re.findall(r"'(\w+)'", block.group(1)) == [e.value for e in Emotion]
