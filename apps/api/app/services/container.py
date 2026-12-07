"""Wires settings into the objects the session handler needs."""

from collections.abc import Callable
from dataclasses import dataclass

from app.config import Settings
from app.db import Store, make_engine
from app.providers.llm import LLMProvider, build_provider
from app.services.llm_client import BudgetGuard, LLMClient
from app.services.pricing import load_pricing, resolve_price
from app.services.tutor import Persona

ProviderFactory = Callable[..., LLMProvider]


@dataclass
class Container:
    settings: Settings
    store: Store
    budget: BudgetGuard
    tutor_llm: LLMClient
    background_llm: LLMClient
    persona: Persona


def build_container(
    settings: Settings, provider_factory: ProviderFactory = build_provider
) -> Container:
    store = Store(make_engine(settings.database_url))
    budget = BudgetGuard(
        settings.llm_budget_usd, settings.llm_budget_margin_usd, store.total_llm_cost
    )
    pricing = load_pricing()

    def client(
        purpose: str, kind: str, model: str, base_url: str, api_key: str, **opts: object
    ) -> LLMClient:
        if not model:
            raise ValueError(f"{purpose}: model is not configured (see .env.example)")
        provider = provider_factory(
            kind,
            base_url=base_url,
            api_key=api_key,
            aws_region=settings.aws_region,
            aws_profile=settings.aws_profile,
        )
        return LLMClient(
            purpose=purpose,
            provider=provider,
            model=model,
            price=resolve_price(model, is_local=provider.is_local, table=pricing),
            budget=budget,
            record=store.add_llm_call,
            opts=dict(opts),
        )

    s = settings
    return Container(
        settings=s,
        store=store,
        budget=budget,
        tutor_llm=client(
            "tutor",
            s.tutor_provider,
            s.tutor_model,
            s.tutor_base_url,
            s.tutor_api_key,
            temperature=s.tutor_temperature,
            max_tokens=s.tutor_max_tokens,
            reasoning_effort=s.tutor_reasoning_effort,
        ),
        background_llm=client(
            "history_summary",
            s.analyzer_provider,
            s.analyzer_model,
            s.analyzer_base_url,
            s.analyzer_api_key,
            temperature=0.2,
            reasoning_effort=s.analyzer_reasoning_effort,
        ),
        persona=Persona(s.character_name, s.character_persona),
    )
