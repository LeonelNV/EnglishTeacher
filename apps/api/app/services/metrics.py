"""Latency and LLM usage over the last calls, for the metrics view (PLAN_V1.md, section 12).
Pure functions over rows the store already keeps; no LLM involved."""

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from app.models import (
    DrillAttempt,
    ErrorRecord,
    FluencyRecord,
    LessonSession,
    LLMCall,
    Session,
    SpeechCall,
    TurnMetrics,
)
from app.services.scenarios import call_mode

# Stages of a voice turn, in pipeline order (TurnMetrics columns).
LATENCIES = (
    "stt_ms",
    "llm_first_token_ms",
    "llm_first_sentence_ms",
    "tts_first_audio_ms",
    "end_to_first_audio_ms",
    "client_end_to_audio_ms",
)


def percentile(values: Sequence[float], q: float) -> float | None:
    """The q-th percentile (0-100) with linear interpolation; None without values."""
    if not 0 <= q <= 100:
        raise ValueError("q must be in [0, 100]")
    if not values:
        return None
    ordered = sorted(values)
    rank = (len(ordered) - 1) * q / 100
    low, high = math.floor(rank), math.ceil(rank)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def latency_stats(rows: Sequence[TurnMetrics]) -> list[dict[str, Any]]:
    """p50 and p95 of each stage; `n` counts the turns that measured it."""
    stats = []
    for name in LATENCIES:
        values = [v for r in rows if (v := getattr(r, name)) is not None]
        stats.append(
            {
                "name": name,
                "n": len(values),
                "p50": _rounded(percentile(values, 50)),
                "p95": _rounded(percentile(values, 95)),
            }
        )
    return stats


# Where the browser opened the app (Session.origin), in display order. Sessions from
# before v2 have none: "unknown".
ORIGINS = ("pc", "lan", "tailnet", "other", "unknown")


def latency_by_origin(
    sessions: Sequence[Session], by_session: dict[str, list[TurnMetrics]]
) -> list[dict[str, Any]]:
    """End-to-end latency per origin (PC, local network, Tailscale): what the browser
    measured (includes the network) and what the server measured (doesn't), plus the
    median network round trip of those calls."""
    groups: dict[str, list[Session]] = defaultdict(list)
    for s in sessions:
        groups[s.origin or "unknown"].append(s)
    rows = []
    for origin in sorted(groups, key=lambda o: ORIGINS.index(o) if o in ORIGINS else len(ORIGINS)):
        group = groups[origin]
        turns = [r for s in group for r in by_session.get(s.id, [])]
        client = [v for r in turns if (v := r.client_end_to_audio_ms) is not None]
        server = [v for r in turns if (v := r.end_to_first_audio_ms) is not None]
        rtts = [s.rtt_ms for s in group if s.rtt_ms is not None]
        rows.append(
            {
                "origin": origin,
                "sessions": len(group),
                "turns": len(client),
                "client_p50": _rounded(percentile(client, 50)),
                "client_p95": _rounded(percentile(client, 95)),
                "server_p50": _rounded(percentile(server, 50)),
                "rtt_p50": _rounded(percentile(rtts, 50)),
            }
        )
    return rows


def llm_usage(calls: Sequence[LLMCall]) -> list[dict[str, Any]]:
    """Calls per purpose (tutor, analyzer, ...): count, errors, p50 time and cost."""
    by_purpose: dict[str, list[LLMCall]] = defaultdict(list)
    for call in calls:
        by_purpose[call.purpose].append(call)
    usage = []
    for purpose, group in sorted(by_purpose.items(), key=lambda kv: -len(kv[1])):
        ok = [c for c in group if c.status == "ok"]
        first_tokens = [c.first_token_ms for c in ok if c.first_token_ms is not None]
        usage.append(
            {
                "purpose": purpose,
                "calls": len(group),
                "errors": sum(1 for c in group if c.status == "error"),
                "p50_total_ms": _rounded(percentile([c.total_ms for c in ok], 50)),
                "p50_first_token_ms": _rounded(percentile(first_tokens, 50)),
                "cost_usd": round(sum(c.cost_usd for c in group), 6),
            }
        )
    return usage


def voice_usage(calls: Sequence[SpeechCall]) -> list[dict[str, Any]]:
    """Per voice: sentences spoken and time to make each one, errors, and how many it
    spoke as the backup of another voice."""
    by_voice: dict[tuple[str, str], list[SpeechCall]] = defaultdict(list)
    for call in calls:
        by_voice[call.provider, call.voice].append(call)
    usage = []
    for (provider, voice), group in sorted(by_voice.items(), key=lambda kv: -len(kv[1])):
        times = [c.total_ms for c in group if c.status == "ok"]
        usage.append(
            {
                "provider": provider,
                "voice": voice,
                "sentences": len(times),
                "p50_ms": _rounded(percentile(times, 50)),
                "p95_ms": _rounded(percentile(times, 95)),
                "errors": sum(1 for c in group if c.status == "error"),
                "as_backup": sum(1 for c in group if c.status == "ok" and c.backup_reason),
            }
        )
    return usage


def metrics_view(
    sessions: Sequence[Session],
    turn_metrics: Sequence[tuple[str, TurnMetrics]],
    calls: Sequence[LLMCall],
    speech: Sequence[SpeechCall] = (),
) -> dict[str, Any]:
    """`/api/metrics` payload. `sessions`: newest first; `turn_metrics`: (session id,
    metrics) of their turns; `calls`: their LLM calls."""
    by_session: dict[str, list[TurnMetrics]] = defaultdict(list)
    for session_id, row in turn_metrics:
        by_session[session_id].append(row)
    cost: dict[str, float] = defaultdict(float)
    for call in calls:
        if call.session_id is not None:
            cost[call.session_id] += call.cost_usd
    per_session = []
    for s in sessions:
        rows = by_session.get(s.id, [])
        server = [r.end_to_first_audio_ms for r in rows if r.end_to_first_audio_ms is not None]
        client = [r.client_end_to_audio_ms for r in rows if r.client_end_to_audio_ms is not None]
        per_session.append(
            {
                "session_id": s.id,
                "started_at": s.started_at.isoformat(),
                "topic": s.topic,
                **call_mode(s.mode, s.scenario_id, s.level),
                "test": s.is_test,
                "origin": s.origin,
                "rtt_ms": _rounded(s.rtt_ms),
                "turns": len(rows),
                "end_to_first_audio_p50": _rounded(percentile(server, 50)),
                "client_end_to_audio_p50": _rounded(percentile(client, 50)),
                "cost_usd": round(cost.get(s.id, 0.0), 6),
            }
        )
    return {
        "sessions": len(sessions),
        "turns": len(turn_metrics),
        "latency": latency_stats([row for _, row in turn_metrics]),
        "by_origin": latency_by_origin(sessions, by_session),
        "per_session": per_session,
        "llm": llm_usage(calls),
        "voices": voice_usage(speech),
    }


# --- do the lessons work? (PLAN_V2.md, section 6.6) ---------------------------------


def _error_rate(
    answers: Iterable[FluencyRecord], error_turns: Counter[int], min_words: int
) -> dict[str, Any]:
    """Mistakes per 100 spoken words in some answers; None with too few words."""
    words = errors = 0
    for answer in answers:
        words += answer.words
        errors += error_turns[answer.turn_id]
    rate = round(errors / words * 100, 2) if words and words >= min_words else None
    return {"words": words, "errors": errors, "per_100_words": rate}


def lesson_progress(
    lessons: Sequence[tuple[LessonSession, Sequence[DrillAttempt]]],
    errors: Sequence[ErrorRecord],
    fluency: Sequence[tuple[Session, FluencyRecord]],
    min_words: int,
) -> list[dict[str, Any]]:
    """Per skill taught, in the order of its first lesson: the drills right on the first
    try in each lesson, and its mistakes per 100 words in the other calls (free talk and
    roleplay) before and after the first lesson. Only spoken answers count: typed ones
    have no word count. A lesson that ended before any drill doesn't count."""
    taught: dict[str, list[dict[str, Any]]] = {}
    first_lesson: dict[str, LessonSession] = {}
    for lesson, attempts in lessons:
        firsts: dict[str, list[bool]] = defaultdict(list)
        for a in attempts:
            if a.attempt_n == 1:
                firsts[a.skill].append(a.result == "correct")
        for skill, results in firsts.items():
            first_lesson.setdefault(skill, lesson)
            taught.setdefault(skill, []).append(
                {
                    "session_id": lesson.session_id,
                    "date": lesson.created_at.isoformat(),
                    "right": sum(results),
                    "drills": len(results),
                }
            )
    calls = [(s, f) for s, f in fluency if s.mode != "lesson" and f.words > 0]
    rows = []
    for skill, done in taught.items():
        start = first_lesson[skill].created_at
        error_turns = Counter(e.turn_id for e in errors if e.skill == skill)
        before = [f for s, f in calls if s.started_at < start]
        after = [f for s, f in calls if s.started_at >= start]
        rows.append(
            {
                "skill": skill,
                "lessons": done,
                "before": _error_rate(before, error_turns, min_words),
                "after": _error_rate(after, error_turns, min_words),
            }
        )
    return rows
