"""Scoring used by scripts/eval_analyzer.py."""

from pathlib import Path

import pytest

from app.services.analyzer import AnalyzedError
from scripts.eval_analyzer import (
    Case,
    Expected,
    in_holdout,
    load_cases,
    score_case,
    selected,
    word_span,
)


def predicted(original: str, skill: str, area: str = "grammar") -> AnalyzedError:
    return AnalyzedError(
        area=area,  # type: ignore[arg-type]
        skill=skill,
        original=original,
        correction="x",
        explanation_es="x",
        severity=1,
    )


CASE = Case(
    id="c1",
    tutor="What did you read?",
    answer="For example, I wrote the seven kingdoms. It depends of my mood.",
    errors=[
        Expected("I wrote", "I read", ["word_choice"]),
        Expected("depends of", "depends on", ["prepositions"]),
    ],
)


def test_word_span_finds_the_phrase_or_its_words() -> None:
    words = ["it", "depends", "of", "my", "mood"]
    assert word_span(words, "depends of") == {1, 2}
    assert word_span(words, "It depends, of course") == {0, 1, 2}  # loose label


def test_a_correction_finds_an_error_when_their_words_overlap() -> None:
    score, notes = score_case(
        CASE, [predicted("It depends of", "prepositions"), predicted("I wrote", "verb_tense")]
    )
    assert (score.precision(), score.recall()) == (1.0, 1.0)
    # Found, but labeled as grammar instead of vocabulary.
    assert (score.skill_ok, score.area_ok) == (1, 1)
    assert notes == ["mislabel  'I wrote': verb_tense (grammar), expected word_choice (vocabulary)"]
    assert score.recall("vocabulary") == 1.0
    assert score.precision("vocabulary") is None  # nothing was predicted as vocabulary


def test_misses_and_invented_corrections() -> None:
    score, notes = score_case(CASE, [predicted("the seven kingdoms", "articles")])
    assert score.precision() == 0.0
    assert score.recall() == 0.0
    assert [n.split()[0] for n in notes] == ["invented", "missed", "missed"]


def test_one_correction_finds_at_most_one_error() -> None:
    case = Case(
        id="c2",
        tutor="",
        answer="Yesterday I go to the store",
        errors=[Expected("I go", "I went", ["past_simple"]), Expected("go to", "", ["verb_tense"])],
    )
    score, _ = score_case(case, [predicted("Yesterday I go to", "past_simple")])
    assert score.recall() == 0.5
    assert score.precision() == 1.0


def test_answers_without_errors_count_invented_corrections() -> None:
    clean = Case(id="c3", tutor="", answer="I went to the beach.", errors=[])
    score, _ = score_case(clean, [predicted("the beach", "articles")])
    assert (score.clean_answers, score.invented) == (1, 1)
    assert score.recall() is None


def test_load_cases_accepts_one_or_several_skills(tmp_path: Path) -> None:
    path = tmp_path / "cases.yaml"
    path.write_text(
        """
- id: a
  tutor: Which teams were playing?
  answer: Today are playing the Heat.
  errors:
    - original: Today are playing the Heat
      correction: Today the Heat are playing
      skill: [word_order, missing_subject]
  reviewed: true
- id: b
  answer: Just for fun.
  errors: []
  skip: true
""",
        encoding="utf-8",
    )
    a, b = load_cases(path)
    assert a.errors[0].skills == ["word_order", "missing_subject"]
    assert a.errors[0].area == "grammar"
    assert a.reviewed and not a.skip
    assert b.skip and b.errors == []

    path.write_text("- id: c\n  answer: x\n  errors: [{original: x, skill: spelling}]\n")
    with pytest.raises(ValueError, match="unknown skill"):
        load_cases(path)


def test_tune_and_holdout_split_the_cases_and_drop_skipped_ones() -> None:
    cases = [Case(f"case-{i}", "", "ok", [], reviewed=True) for i in range(40)]
    cases.append(Case(id="skipped", tutor="", answer="ok", errors=[], skip=True, reviewed=True))
    tune = selected(cases, include_unreviewed=False, split="tune")
    holdout = selected(cases, include_unreviewed=False, split="holdout")
    assert holdout and tune
    assert {c.id for c in tune} | {c.id for c in holdout} == {f"case-{i}" for i in range(40)}
    assert not {c.id for c in tune} & {c.id for c in holdout}
    assert all(in_holdout(c.id) for c in holdout)  # fixed: the same ids every run
