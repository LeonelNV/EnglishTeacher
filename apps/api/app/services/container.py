"""Wires settings into the objects the session handler needs."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from app.config import Settings
from app.db import Store, make_engine
from app.providers.google_tts import GoogleTTS
from app.providers.llm import LLMProvider, build_provider
from app.providers.stt import SecondOpinionSTT, STTProvider
from app.providers.tts import TTSProvider
from app.services.llm_client import BudgetGuard, LLMClient
from app.services.pricing import load_pricing, resolve_price
from app.services.speaker import Speaker
from app.services.tutor import Persona

ProviderFactory = Callable[..., LLMProvider]
log = logging.getLogger(__name__)


@dataclass
class Container:
    settings: Settings
    store: Store
    budget: BudgetGuard
    tutor_llm: LLMClient
    background_llm: LLMClient
    persona: Persona
    # Same provider and model as background_llm, recorded as "analyzer".
    analyzer_llm: LLMClient | None = None
    # Same again, recorded as "goals": the roleplay goal tracker.
    goals_llm: LLMClient | None = None
    # Lessons: the plan (explanation and drills) and the drill evaluator.
    lesson_llm: LLMClient | None = None
    drill_llm: LLMClient | None = None
    # None when the setting is "none": voice turns are refused, text still works.
    stt: STTProvider | None = None
    tts: Speaker | None = None
    # Literal transcription for the error analysis (keeps the learner's own grammar);
    # None: the analysis uses the conversation transcript.
    analysis_stt: STTProvider | None = None


def build_speech(settings: Settings) -> tuple[STTProvider | None, TTSProvider | None]:
    """Loads and warms up the speech models (tens of seconds the first time: downloads).
    The TTS is always the local one: with a cloud voice, it is the backup."""
    stt: STTProvider | None = None
    tts: TTSProvider | None = None
    if settings.stt_provider == "local":
        from app.providers.stt import WhisperSTT

        whisper = WhisperSTT(
            settings.whisper_model, settings.whisper_device, settings.whisper_compute_type
        )
        whisper.warm_up()
        stt = whisper
    if settings.tts_provider != "none":
        from app.providers.tts import KokoroTTS

        kokoro = KokoroTTS(settings.tts_voice, settings.tts_speed, settings.tts_device)
        kokoro.warm_up()
        tts = kokoro
    return stt, tts


def build_speaker(settings: Settings, local: TTSProvider, store: Store) -> Speaker:
    if settings.tts_provider != "google":
        return Speaker(local, record=store.add_speech_call)
    if not settings.google_tts_api_key:
        raise ValueError("TTS_PROVIDER=google needs GOOGLE_TTS_API_KEY (see .env.example)")
    cloud = GoogleTTS(
        settings.google_tts_api_key,
        settings.google_tts_voice,
        settings.tts_speed,
        settings.google_tts_timeout_s,
    )
    return Speaker(
        cloud,
        backup=local,
        record=store.add_speech_call,
        chars_since=store.speech_chars_since,
        monthly_chars=settings.google_tts_monthly_chars,
    )


def build_analysis_stt(settings: Settings) -> STTProvider | None:
    """The second, literal Whisper pass of the error analysis (first run downloads it)."""
    if settings.stt_provider != "local" or not settings.analysis_stt_model:
        return None
    from app.providers.stt import WhisperSTT

    whisper = WhisperSTT(
        settings.analysis_stt_model, settings.whisper_device, settings.whisper_compute_type
    )
    whisper.warm_up()
    return whisper


def build_container(
    settings: Settings,
    provider_factory: ProviderFactory = build_provider,
    speech: Callable[[Settings], tuple[STTProvider | None, TTSProvider | None]] = build_speech,
    analysis_speech: Callable[[Settings], STTProvider | None] = build_analysis_stt,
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
    stt, tts = speech(s)
    analysis_stt = analysis_speech(s) if s.analysis_enabled else None
    if stt is not None and analysis_stt is not None and s.stt_second_opinion_below > 0:
        # The analysis model is already loaded: the recheck needs no more VRAM.
        stt = SecondOpinionSTT(stt, analysis_stt, s.stt_second_opinion_below)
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
        analyzer_llm=client(
            "analyzer",
            s.analyzer_provider,
            s.analyzer_model,
            s.analyzer_base_url,
            s.analyzer_api_key,
            temperature=0,
            max_tokens=s.analyzer_max_tokens,
            reasoning_effort=s.analyzer_reasoning_effort,
        )
        if s.analysis_enabled
        else None,
        goals_llm=client(
            "goals",
            s.analyzer_provider,
            s.analyzer_model,
            s.analyzer_base_url,
            s.analyzer_api_key,
            temperature=0,
            max_tokens=s.analyzer_max_tokens,
            reasoning_effort=s.analyzer_reasoning_effort,
        ),
        lesson_llm=client(
            "lesson_plan",
            s.analyzer_provider,
            s.analyzer_model,
            s.analyzer_base_url,
            s.analyzer_api_key,
            temperature=0.4,
            max_tokens=s.analyzer_max_tokens,
            reasoning_effort=s.analyzer_reasoning_effort,
        ),
        drill_llm=client(
            "drill_eval",
            s.analyzer_provider,
            s.analyzer_model,
            s.analyzer_base_url,
            s.analyzer_api_key,
            temperature=0,
            max_tokens=s.analyzer_max_tokens,
            reasoning_effort=s.analyzer_reasoning_effort,
        ),
        persona=Persona(s.character_name, s.character_persona),
        stt=stt,
        tts=build_speaker(s, tts, store) if tts is not None else None,
        analysis_stt=analysis_stt,
    )
