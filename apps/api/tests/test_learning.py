"""Phase 4 building blocks: score update, skills, fluency, analyzer output checks and
the learning profile."""

import json

import pytest

from app.models import ErrorRecord, FluencyRecord, SkillObservation, SkillState
from app.providers.stt import Word
from app.services.analyzer import AnalyzedError, Analyzer, AnalyzerOutput, clean_output
from app.services.fluency import Fragment, count_fillers, fluency_stats
from app.services.llm_client import LLMError
from app.services.profile import profile_summary, session_summary
from app.services.scoring import update_score
from app.services.skills import normalize_skill, skills_for_prompt
from tests.fakes import FakeProvider, make_client

# --- score -------------------------------------------------------------------------


def test_correct_use_moves_toward_one() -> None:
    assert update_score(0.5, correct=True) == pytest.approx(0.575)
    assert update_score(0.9, correct=True) == pytest.approx(0.915)


def test_error_moves_toward_zero_more_when_severe() -> None:
    assert update_score(0.5, correct=False, severity=3) == pytest.approx(0.425)
    assert update_score(0.5, correct=False, severity=1) == pytest.approx(0.475)
    assert update_score(0.5, correct=False, severity=1) > update_score(
        0.5, correct=False, severity=2
    )


def test_score_stays_in_range_and_alpha_is_checked() -> None:
    score = 0.5
    for _ in range(200):
        score = update_score(score, correct=False, severity=3)
    assert 0 <= score < 0.001
    for _ in range(200):
        score = update_score(score, correct=True)
    assert 0.999 < score <= 1
    with pytest.raises(ValueError):
        update_score(0.5, correct=True, alpha=0)


# --- skills ------------------------------------------------------------------------


def test_skills_map_to_the_closed_list() -> None:
    assert normalize_skill("Past Simple Irregular", "grammar") == (
        "past_simple_irregular",
        "grammar",
    )
    # A known skill keeps its own area even if the model filed it elsewhere.
    assert normalize_skill("collocations", "grammar") == ("collocations", "vocabulary")
    assert normalize_skill("tense_harmony_extreme", "grammar") == ("other_grammar", "grammar")
    assert "grammar: articles" in skills_for_prompt()


# --- fluency -----------------------------------------------------------------------


def words(*items: tuple[str, float, float]) -> list[Word]:
    return [Word(text, start, end, 0.9) for text, start, end in items]


def test_fillers() -> None:
    said = [
        "Um,",
        "there",
        "is",
        "not,",
        "like,",
        "um,",
        "a",
        "lot.",
        "I",
        "like",
        "baseball,",
        "you",
        "know",
    ]
    assert count_fillers(said) == 4  # um, like (filler), um, you know; not "I like"


def test_fluency_across_fragments() -> None:
    first = Fragment(words(("I", 0.3, 0.5), ("like", 0.5, 0.8), ("to", 0.8, 1.0)), started_at=10)
    # The learner paused 1.5 s; the VAD ended the turn; they went on.
    second = Fragment(
        words(("play", 0.3, 0.6), ("um", 0.6, 0.9), ("baseball", 1.6, 2.1)), started_at=12.2
    )
    stats = fluency_stats([first, second])
    assert stats.words == 5
    assert stats.fillers == 1
    assert stats.fragments == 2
    assert stats.long_pauses == 2  # 11.0 -> 12.5 and 13.1 -> 13.8
    assert stats.avg_pause_ms == 1100
    assert stats.speaking_ms == 1800  # 10.3 -> 14.3 minus 2.2 s of pauses
    assert stats.wpm == pytest.approx(166.7)


def test_fluency_without_words() -> None:
    stats = fluency_stats([Fragment([], 0)])
    assert (stats.words, stats.wpm, stats.long_pauses) == (0, None, 0)


# --- analyzer output ---------------------------------------------------------------

ANSWER = "Today are playing the Miami Heat. For most of the people is hard, I goed home."


def error(original: str, correction: str, skill: str = "subject_verb_agreement") -> AnalyzedError:
    return AnalyzedError(
        area="grammar",
        skill=skill,
        original=original,
        correction=correction,
        explanation_es="Explicación.",
        severity=2,
    )


def test_clean_output_keeps_real_errors_and_maps_skills() -> None:
    output = AnalyzerOutput(
        errors=[
            error("Today are playing", "Today they are playing", "Missing Subject"),
            error("people is hard", "people it's hard"),
        ],
        well_used=["past_simple", "subject_verb_agreement", "made_up_skill"],
    )
    result = clean_output(output, ANSWER, set())
    assert [(e.original, e.skill) for e in result.errors] == [
        ("Today are playing", "missing_subject"),
        ("people is hard", "subject_verb_agreement"),
    ]
    # Unknown skills and skills just got wrong are not reinforced.
    assert result.well_used == [("past_simple", "grammar")]


def test_clean_output_drops_untrustworthy_corrections() -> None:
    output = AnalyzerOutput(
        errors=[
            error("Today are playing", "today are playing"),  # changes nothing
            error("I has gone", "I have gone"),  # not what the learner said
            error("I goed", "I went", "past_simple_irregular"),  # touches an unsure word
            error("people is hard", "people it's hard"),
            error("people is hard", "it is hard for most people"),  # duplicate
        ]
    )
    result = clean_output(output, ANSWER, {"goed"})
    assert [e.original for e in result.errors] == ["people is hard"]


async def test_analyzer_calls_the_llm_with_context_and_retries_bad_json() -> None:
    good = {
        "errors": [
            {
                "area": "grammar",
                "skill": "missing_subject",
                "original": "Today are playing",
                "correction": "Today they are playing",
                "explanation_es": "Falta el sujeto.",
                "severity": 2,
            }
        ],
        "well_used": [],
    }
    provider = FakeProvider(json_replies=["{not json", json.dumps(good)])
    client, recorder = make_client(provider, purpose="analyzer")
    result = await Analyzer(client).analyze("Who is playing?", ANSWER, {"goed"})
    assert [e.original for e in result.errors] == ["Today are playing"]
    system, user = provider.calls[0]
    assert "Skills" in system["content"] and "past_simple_irregular" in system["content"]
    assert 'Tutor said: "Who is playing?"' in user["content"]
    assert "unsure about: goed" in user["content"]
    assert [c.status for c in recorder.calls] == ["error", "ok"]


async def test_analyzer_gives_up_after_two_bad_replies() -> None:
    client, _ = make_client(FakeProvider(json_replies=["nope", '{"errors": [{"area": "x"}]}']))
    with pytest.raises(LLMError):
        await Analyzer(client).analyze("", ANSWER, set())


# --- profile -----------------------------------------------------------------------


def state(skill: str, score: float, n: int = 5, area: str = "grammar") -> SkillState:
    return SkillState(user_id="local", skill=skill, area=area, score=score, n_observations=n)


def test_profile_summary_needs_enough_observations() -> None:
    assert profile_summary([]) is None
    assert profile_summary([state("articles", 0.2, n=2)]) is None
    summary = profile_summary(
        [
            state("articles", 0.2),
            state("prepositions", 0.3),
            state("past_simple", 0.45),
            state("plurals", 0.4),
            state("word_choice", 0.8, area="vocabulary"),
            state("questions", 0.7),
            state("pronouns", 0.6),
        ]
    )
    assert summary == (
        "Weak skills, practice these: articles (grammar), prepositions (grammar), "
        "plurals (grammar).\nStrong skills, no need to push: word choice, questions."
    )


def test_session_summary() -> None:
    def err(skill: str, severity: int, area: str = "grammar") -> ErrorRecord:
        return ErrorRecord(
            session_id="s",
            turn_id=1,
            area=area,
            skill=skill,
            original=f"bad {skill}",
            correction=f"good {skill}",
            explanation_es="porque sí",
            severity=severity,
        )

    def obs(skill: str, correct: bool) -> SkillObservation:
        return SkillObservation(
            user_id="local",
            session_id="s",
            turn_id=1,
            skill=skill,
            area="grammar",
            correct=correct,
            score_after=0.5,
        )

    errors = [
        err("articles", 1),
        err("articles", 2),
        err("prepositions", 1),
        err("idioms", 1, "vocabulary"),
    ]
    observations = [obs("past_simple", True), obs("past_simple", True), obs("articles", True)]
    fluency = [
        FluencyRecord(
            turn_id=1,
            session_id="s",
            words=30,
            speaking_ms=12_000,
            long_pauses=2,
            avg_pause_ms=800,
            fillers=3,
        ),
        FluencyRecord(
            turn_id=2, session_id="s", words=10, speaking_ms=4_000, long_pauses=0, fillers=1
        ),
    ]
    summary = session_summary(errors, observations, fluency, answers=3)
    assert summary["strengths"] == [{"skill": "past_simple", "area": "grammar", "count": 2}]
    assert [f["skill"] for f in summary["focus_areas"]] == ["articles", "prepositions", "idioms"]
    assert summary["focus_areas"][0]["count"] == 2
    assert summary["focus_areas"][0]["example"]["original"] == "bad articles"
    assert summary["errors_by_area"] == {"grammar": 3, "vocabulary": 1, "fluency": 0}
    assert summary["stats"] == {
        "answers": 3,
        "words": 40,
        "avg_words_per_answer": 20.0,
        "wpm": 150.0,
        "long_pauses": 2,
        "avg_pause_ms": 800,
        "fillers": 4,
    }
