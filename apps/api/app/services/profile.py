"""Learning profile: what the tutor is told at the start of a call, and the summary
shown when the call ends (PLAN_V1.md, sections 10 and 12). No LLM involved."""

from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import Any

from app.models import (
    ErrorRecord,
    FluencyRecord,
    Session,
    SkillObservation,
    SkillReview,
    SkillState,
)
from app.services.scenarios import call_mode
from app.services.scoring import MIN_OBSERVATIONS_FOR_PROFILE
from app.services.skills import AREAS

WEAKEST = 3
STRONGEST = 2
TREND_POINTS = 20  # scores shown per skill in the profile view
RECENT_ERRORS = 3  # examples per skill in the profile view
FLUENCY_SESSIONS = 20


def _label(skill: str) -> str:
    return skill.replace("_", " ")


def focus_skills(states: Sequence[SkillState]) -> tuple[list[SkillState], list[SkillState]]:
    """(weak, strong): the 3 weakest skills with enough observations and the 2
    strongest. What the tutor is told, and what the profile view highlights."""
    known = [s for s in states if s.n_observations >= MIN_OBSERVATIONS_FOR_PROFILE]
    by_score = sorted(known, key=lambda s: (s.score, -s.n_observations))
    weak = [s for s in by_score if s.score < 0.5][:WEAKEST]
    strong = [s for s in reversed(by_score) if s.score > 0.5 and s not in weak][:STRONGEST]
    return weak, strong


def profile_summary(states: Sequence[SkillState]) -> str | None:
    """`focus_skills` as text for the tutor prompt. None until there is enough data."""
    weak, strong = focus_skills(states)
    lines = []
    if weak:
        items = ", ".join(f"{_label(s.skill)} ({s.area})" for s in weak)
        lines.append(f"Weak skills, practice these: {items}.")
    if strong:
        items = ", ".join(_label(s.skill) for s in strong)
        lines.append(f"Strong skills, no need to push: {items}.")
    return "\n".join(lines) or None


def session_summary(
    errors: Sequence[ErrorRecord],
    observations: Sequence[SkillObservation],
    fluency: Sequence[FluencyRecord],
    answers: int,
) -> dict[str, Any]:
    """`session.summary` payload: strengths, focus areas, errors by area and stats.
    `answers`: learner answers analyzed (typed ones have no fluency record)."""
    correct = Counter(o.skill for o in observations if o.correct)
    weight: Counter[str] = Counter()
    examples: dict[str, ErrorRecord] = {}
    for e in errors:
        weight[e.skill] += e.severity
        if e.skill not in examples or e.severity > examples[e.skill].severity:
            examples[e.skill] = e
    area_of = {o.skill: o.area for o in observations}
    strengths = [
        {"skill": skill, "area": area_of.get(skill, ""), "count": n}
        for skill, n in correct.most_common()
        if skill not in weight
    ][:3]
    focus_areas = [
        {
            "skill": skill,
            "area": examples[skill].area,
            "count": sum(1 for e in errors if e.skill == skill),
            "example": {
                "original": examples[skill].original,
                "correction": examples[skill].correction,
                "explanation_es": examples[skill].explanation_es,
            },
        }
        for skill, _ in weight.most_common(3)
    ]
    by_area = Counter(e.area for e in errors)
    return {
        "strengths": strengths,
        "focus_areas": focus_areas,
        "errors_by_area": {area: by_area.get(area, 0) for area in AREAS},
        "stats": {"answers": answers, **fluency_stats(fluency)},
    }


def fluency_stats(fluency: Sequence[FluencyRecord]) -> dict[str, Any]:
    """Words, speed, pauses and fillers over some spoken answers."""
    spoken = [f for f in fluency if f.words > 0]
    speaking_ms = sum(f.speaking_ms for f in spoken)
    words = sum(f.words for f in spoken)
    pauses = [f for f in spoken if f.avg_pause_ms is not None]
    return {
        "words": words,
        "avg_words_per_answer": round(words / len(spoken), 1) if spoken else None,
        "wpm": round(words / speaking_ms * 60_000, 1) if speaking_ms >= 1000 else None,
        "long_pauses": sum(f.long_pauses for f in spoken),
        "avg_pause_ms": (
            round(sum((f.avg_pause_ms or 0) * f.long_pauses for f in pauses))
            // max(1, sum(f.long_pauses for f in pauses))
            if pauses
            else None
        ),
        "fillers": sum(f.fillers for f in spoken),
    }


def profile_view(
    states: Sequence[SkillState],
    observations: Sequence[SkillObservation],
    errors: Sequence[ErrorRecord],
    fluency: Sequence[tuple[Session, FluencyRecord]],
    reviews: Sequence[SkillReview] = (),
) -> dict[str, Any]:
    """`/api/profile` payload: every skill with its score, trend, recent errors and
    next review (if a lesson taught it), the skills the tutor focuses on, and fluency
    per call. Rows oldest first."""
    review_of = {r.skill: {"box": r.box, "next_due": r.next_due.isoformat()} for r in reviews}
    trend: dict[str, list[float]] = defaultdict(list)
    for o in observations:
        trend[o.skill].append(round(o.score_after, 3))
    recent: dict[str, list[dict[str, str]]] = defaultdict(list)
    for e in reversed(errors):
        shown = recent[e.skill]
        repeated = any(r["original"] == e.original for r in shown)
        if len(shown) < RECENT_ERRORS and not repeated:
            shown.append(
                {
                    "original": e.original,
                    "correction": e.correction,
                    "explanation_es": e.explanation_es,
                }
            )
    area_rank: dict[str, int] = {area: i for i, area in enumerate(AREAS)}
    ordered = sorted(states, key=lambda s: (area_rank.get(s.area, len(AREAS)), s.score))
    skills = [
        {
            "skill": s.skill,
            "area": s.area,
            "score": round(s.score, 3),
            "n_observations": s.n_observations,
            "trend": trend[s.skill][-TREND_POINTS:],
            "recent_errors": recent[s.skill],
            "review": review_of.get(s.skill),
        }
        for s in ordered
    ]
    weak, strong = focus_skills(states)
    by_session: dict[str, tuple[Session, list[FluencyRecord]]] = {}
    for session, record in fluency:
        by_session.setdefault(session.id, (session, []))[1].append(record)
    calls = []
    for session, records in list(by_session.values())[-FLUENCY_SESSIONS:]:
        stats = fluency_stats(records)
        words = stats["words"]
        calls.append(
            {
                "session_id": session.id,
                "started_at": session.started_at.isoformat(),
                **call_mode(session.mode, session.scenario_id, session.level),
                "answers": len(records),
                "words": words,
                "wpm": stats["wpm"],
                "fillers_per_100_words": round(stats["fillers"] / words * 100, 1)
                if words
                else None,
                "long_pauses": stats["long_pauses"],
            }
        )
    return {
        "skills": skills,
        "weak": [s.skill for s in weak],
        "strong": [s.skill for s in strong],
        "min_observations": MIN_OBSERVATIONS_FOR_PROFILE,
        "fluency": calls,
        # Answers with a correction, a skill used well or fluency stats.
        "answers_analyzed": len(
            {o.turn_id for o in observations}
            | {e.turn_id for e in errors}
            | {f.turn_id for _, f in fluency}
        ),
    }
