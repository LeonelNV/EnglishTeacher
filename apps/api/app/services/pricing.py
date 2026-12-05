"""Model prices (app/pricing.toml) and cost estimation."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from app.providers.llm import TokenUsage

DEFAULT_PRICING_FILE = Path(__file__).resolve().parent.parent / "pricing.toml"


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float

    def cost(self, usage: TokenUsage) -> float:
        return (
            (usage.input_tokens or 0) * self.input_per_mtok
            + (usage.output_tokens or 0) * self.output_per_mtok
        ) / 1_000_000


FREE = ModelPrice(0.0, 0.0)


def normalize_model_id(model: str) -> str:
    return model.removeprefix("models/")


def load_pricing(path: Path = DEFAULT_PRICING_FILE) -> dict[str, ModelPrice]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return {
        normalize_model_id(model): ModelPrice(float(p["input"]), float(p["output"]))
        for model, p in data.get("models", {}).items()
    }


class PricingError(Exception):
    pass


def resolve_price(model: str, *, is_local: bool, table: dict[str, ModelPrice]) -> ModelPrice:
    """Local models are free. Paid models must be priced, or spending could go untracked."""
    if is_local:
        return FREE
    price = table.get(normalize_model_id(model))
    if price is None:
        raise PricingError(
            f"No price for model '{model}'. Add it to app/pricing.toml before using it, "
            "so its cost counts against LLM_BUDGET_USD."
        )
    return price


def estimate_tokens(text: str) -> int:
    """Rough fallback (~4 chars/token) when a stream ends before reporting usage."""
    return max(1, len(text) // 4) if text else 0
