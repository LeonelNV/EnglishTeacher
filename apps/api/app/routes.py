"""Read-only HTTP views of the learning profile and the latency metrics (phase 5).

Handlers are plain functions: FastAPI runs them in a thread, so the synchronous
SQLite queries never block the event loop that serves the voice sessions.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request

from app.services.container import Container
from app.services.lessons import choose_skills
from app.services.metrics import lesson_progress, metrics_view
from app.services.profile import profile_view
from app.services.scenarios import levels, scenarios

router = APIRouter(prefix="/api")

# Single local user for now (PLAN_V1.md: no accounts in v1).
USER_ID = "local"


def _container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


@router.get("/profile")
def profile(request: Request) -> dict[str, Any]:
    container = _container(request)
    store = container.store
    view = profile_view(
        store.skill_states(USER_ID),
        store.skill_observations(USER_ID),
        store.user_errors(USER_ID),
        store.user_fluency(USER_ID),
        store.skill_reviews(USER_ID),
    )
    view["review_boxes"] = len(container.settings.lesson_review_days)
    return view


@router.get("/metrics")
def metrics(
    request: Request,
    sessions: Annotated[int, Query(ge=0, le=1000, description="last N calls; 0 = all")] = 10,
    mode: Annotated[
        Literal["free", "roleplay", "lesson"] | None, Query(description="only calls of this mode")
    ] = None,
) -> dict[str, Any]:
    container = _container(request)
    store = container.store
    recent = store.recent_sessions_with_metrics(USER_ID, sessions or None, mode)
    ids = [s.id for s in recent]
    view = metrics_view(
        recent, store.turn_metrics_of(ids), store.llm_calls_of(ids), store.speech_calls_of(ids)
    )
    speaker = container.tts
    # Only a cloud voice has a monthly limit.
    view["voice_chars"] = (
        {"month": speaker.month_chars(), "limit": speaker.monthly_chars}
        if speaker is not None and speaker.monthly_chars
        else None
    )
    # Every lesson, whatever the filter: progress shows over time.
    min_words = container.settings.lesson_metrics_min_words
    view["lessons"] = {
        "min_words": min_words,
        "skills": lesson_progress(
            store.user_lessons(USER_ID),
            store.user_errors(USER_ID),
            store.user_fluency(USER_ID),
            min_words,
        ),
    }
    guard = container.budget
    view["budget"] = {"spent_usd": round(guard.spent(), 6), "limit_usd": guard.limit_usd}
    return view


@router.get("/scenarios")
def list_scenarios() -> dict[str, list[dict[str, object]]]:
    """Roleplay scenes for the start screen (title, goals with their first level, hint
    phrases) and the levels to pick from."""
    return {
        "levels": [lvl.public() for lvl in levels().values()],
        "scenarios": [s.public() for s in scenarios().values()],
    }


@router.get("/lesson/next")
def next_lesson(request: Request) -> dict[str, Any]:
    """What the next lesson teaches and why (the lesson call picks the same skills)."""
    container = _container(request)
    store, s = container.store, container.settings
    choices = choose_skills(
        store.skill_states(USER_ID),
        store.skill_reviews(USER_ID),
        datetime.now(UTC),
        s.lesson_skills,
    )
    return {
        "skills": [c.public() for c in choices],
        "starter": any(c.reason == "starter" for c in choices),
        "warmup_s": s.lesson_warmup_s,
        "drills": s.lesson_drills,
    }
