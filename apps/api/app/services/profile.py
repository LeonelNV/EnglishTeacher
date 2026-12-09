"""Learning profile: what the tutor is told at the start of a call, and the summary
shown when the call ends (PLAN_V1.md, sections 10 and 12). No LLM involved."""

from collections import Counter
from collections.abc import Sequence
from typing import Any

from app.models import ErrorRecord, FluencyRecord, SkillObservation, SkillState
from app.services.scoring import MIN_OBSERVATIONS_FOR_PROFILE
from app.services.skills import AREAS

WEAKEST = 3
STRONGEST = 2


def _label(skill: str) -> str:
    return skill.replace("_", " ")


def profile_summary(states: Sequence[SkillState]) -> str | None:
    """The 3 weakest skills with enough observations and the 2 strongest, for the
    tutor prompt. None until there is enough data."""
    known = [s for s in states if s.n_observations >= MIN_OBSERVATIONS_FOR_PROFILE]
    if not known:
        return None
    by_score = sorted(known, key=lambda s: (s.score, -s.n_observations))
    weak = [s for s in by_score if s.score < 0.5][:WEAKEST]
    strong = [s for s in reversed(by_score) if s.score > 0.5 and s not in weak][:STRONGEST]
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
    spoken = [f for f in fluency if f.words > 0]
    speaking_ms = sum(f.speaking_ms for f in spoken)
    words = sum(f.words for f in spoken)
    pauses = [f for f in spoken if f.avg_pause_ms is not None]
    stats = {
        "answers": answers,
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
    return {
        "strengths": strengths,
        "focus_areas": focus_areas,
        "errors_by_area": {area: by_area.get(area, 0) for area in AREAS},
        "stats": stats,
    }
