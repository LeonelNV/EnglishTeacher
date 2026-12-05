"""Application settings, loaded from environment variables (and `.env` when present)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProvider = Literal["openai_compatible", "anthropic", "bedrock"]

_API_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _API_DIR.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Repo-root .env is the canonical one; apps/api/.env overrides it if present.
        env_file=(_REPO_ROOT / ".env", _API_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Tutor LLM
    tutor_provider: LLMProvider = "openai_compatible"
    tutor_model: str = ""
    tutor_base_url: str = ""
    tutor_api_key: str = ""

    # Analyzer LLM
    analyzer_provider: LLMProvider = "openai_compatible"
    analyzer_model: str = ""
    analyzer_base_url: str = ""
    analyzer_api_key: str = ""

    # AWS (bedrock provider)
    aws_region: str = "us-east-1"
    aws_profile: str = ""

    # Speech
    stt_provider: Literal["local", "openai"] = "local"
    whisper_model: str = "small.en"
    whisper_device: Literal["cuda", "cpu"] = "cuda"
    whisper_compute_type: str = "int8"
    tts_voice: str = "af_heart"
    save_audio: bool = False

    # Character
    character_name: str = ""
    character_persona: str = ""

    # Conversation / profile
    history_turns: int = 12
    profile_alpha: float = 0.15

    # Infra
    database_url: str = "sqlite:///./data/tutor.db"
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
