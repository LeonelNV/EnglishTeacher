"""Skill score update (PLAN_V1.md, section 10): simple and explainable on purpose.

The score of a skill is in [0, 1] and starts at 0.5. Using it correctly moves it a
step `alpha` toward 1; an error moves it toward 0, more for a severe error. Kept as a
pure function so it can be swapped (for example for Bayesian Knowledge Tracing).
"""

INITIAL_SCORE = 0.5
MIN_OBSERVATIONS_FOR_PROFILE = 3


def update_score(score: float, *, correct: bool, severity: int = 1, alpha: float = 0.15) -> float:
    """`severity`: 1 minor, 2 affects clarity, 3 prevents understanding (errors only)."""
    if not 0 < alpha <= 1:
        raise ValueError("alpha must be in (0, 1]")
    if correct:
        new = score + alpha * (1 - score)
    else:
        weight = min(max(severity, 1), 3) / 3
        new = score - alpha * weight * score
    return min(1.0, max(0.0, new))
