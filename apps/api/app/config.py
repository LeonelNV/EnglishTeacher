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
        # `CHARACTER_NAME=` (empty, as in .env.example) means "use the default".
        env_ignore_empty=True,
    )

    # Tutor LLM
    tutor_provider: LLMProvider = "openai_compatible"
    tutor_model: str = ""
    tutor_base_url: str = ""
    tutor_api_key: str = ""
    tutor_reasoning_effort: str = ""
    tutor_temperature: float = 0.8
    tutor_max_tokens: int = 400
    # Retry once if the first token takes longer than this (seconds; 0 disables).
    tutor_first_token_timeout_s: float = 4.0

    # Analyzer LLM (also runs background tasks such as the rolling history summary)
    analyzer_provider: LLMProvider = "openai_compatible"
    analyzer_model: str = ""
    analyzer_base_url: str = ""
    analyzer_api_key: str = ""
    analyzer_reasoning_effort: str = ""
    analyzer_max_tokens: int = 1500

    # Error analysis of each learner answer (runs in the background, phase 4).
    analysis_enabled: bool = True
    # Literal Whisper pass for the analysis: the conversation model (small.en) tidies the
    # learner's grammar ("Today are playing" -> "Today I'm playing"). "" = analyze the
    # conversation transcript. Needs ~0.9 GB more VRAM.
    analysis_stt_model: str = "large-v3-turbo"
    # How fast skill scores move (PLAN_V1.md, section 10).
    skill_alpha: float = 0.15
    # On hang-up, wait at most this long for pending analyses before the summary.
    summary_wait_s: float = 10.0

    # Spend guard: paid LLM calls stop once recorded spend reaches budget - margin.
    llm_budget_usd: float = 5.0
    llm_budget_margin_usd: float = 0.5

    # AWS (bedrock provider)
    aws_region: str = "us-east-1"
    aws_profile: str = ""

    # Speech. "none" disables voice (text chat still works); the speech models need
    # `uv sync --group speech`.
    stt_provider: Literal["local", "none"] = "local"
    whisper_model: str = "small.en"
    whisper_device: Literal["cuda", "cpu"] = "cuda"
    whisper_compute_type: str = "int8"
    # "google": Google Cloud (Chirp 3: HD), with Kokoro as the backup voice.
    tts_provider: Literal["kokoro", "google", "none"] = "kokoro"
    tts_voice: str = "af_heart"
    tts_speed: float = 1.0
    tts_device: Literal["cuda", "cpu"] = "cuda"
    google_tts_api_key: str = ""
    google_tts_voice: str = "en-US-Chirp3-HD-Leda"
    # A sentence that takes longer than this is spoken by Kokoro instead.
    google_tts_timeout_s: float = 3.0
    # Characters per month (UTC) before Kokoro takes over. The free tier is 1 million;
    # the margin covers other uses of the key and Google's month starting hours later.
    google_tts_monthly_chars: int = 900_000
    # Give Whisper what was said just before (Aria's last words, the learner's earlier
    # fragments of the same answer) to help with names and topic words. Off until
    # scripts/stt_eval.py shows it helps: a prompt can also make Whisper invent words.
    whisper_context: bool = False
    # Second opinion: when the conversation model is less sure than this of some word,
    # the analysis model (ANALYSIS_STT_MODEL) transcribes the turn again. Catches names
    # and Spanish words small.en mishears, for ~1.3 s more on those turns (about one in
    # four). 0 = off. 0.4 chosen on the learner's calls (docs/bitacora.md).
    stt_second_opinion_below: float = 0.4
    # Keep the learner's audio of each voice turn (16 kHz WAV + manifest) for STT
    # evaluation (scripts/stt_eval.py) and later pronunciation work. Local only.
    save_audio: bool = False
    audio_dir: str = "./data/audio"
    # If a transcript sounds unfinished ("so right now I'm..."), wait until this many
    # seconds after the end of speech for the learner to go on (0 disables).
    turn_hold_s: float = 1.5

    # Character
    character_name: str = "Aria"
    character_persona: str = "a 20-year-old woman who is relaxed, patient, funny and charismatic"

    # Conversation / profile
    history_turns: int = 12
    profile_alpha: float = 0.15
    # A call cut off (phone locked, network lost) can be continued within this many
    # seconds of the disconnect, with its history (PLAN_V2.md, section 4.3).
    resume_window_s: float = 1800.0
    # The server pings the browser this often during a call to measure the network
    # round trip (metrics by origin). It also keeps idle connections alive. 0 = off.
    ping_interval_s: float = 5.0

    # Roleplay: once Aria said goodbye at the end of the scene, the call ends by itself
    # after this many seconds of silence (0 = the learner hangs up).
    roleplay_end_after_s: float = 2.0

    # Lessons (PLAN_V2.md, section 6). Skills taught per lesson (1 or 2), the free
    # warm-up before the explanation (seconds) and the spoken drills after it.
    lesson_skills: int = 1
    lesson_warmup_s: float = 180.0
    lesson_drills: int = 4
    # Spaced review (Leitner): days until the next review in each box, and the share
    # of drills right on the first try that moves a skill up a box.
    lesson_review_days: list[int] = [1, 3, 7, 14, 30]
    lesson_pass_ratio: float = 0.8
    # /metrics compares a skill's mistakes per 100 words before and after its first
    # lesson only with at least this many spoken words on each side. One skill's mistakes
    # are rare (about 1 in 1000 words): with fewer words, "none after" means nothing.
    lesson_metrics_min_words: int = 1000

    # Infra
    database_url: str = "sqlite:///./data/tutor.db"
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
