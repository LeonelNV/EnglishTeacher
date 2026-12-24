"""The drill evaluation (scripts/eval_drills.py): the set, the checks and the scoring."""

from pathlib import Path

import pytest

from app.services.lessons import DrillEval
from scripts.eval_drills import GRADES, Case, Graded, feedback_problems, load_cases, summary


def case(grade: str = "correct", attempt: int = 1, case_id: str = "c") -> Case:
    return Case.model_validate(
        {
            "id": case_id,
            "drill": {
                "skill": "articles",
                "type": "fix",
                "instruction": "A word is missing.",
                "shown": "He is doctor.",
                "expected": "He's a doctor.",
            },
            "attempt": attempt,
            "answer": "He's a doctor.",
            "grade": grade,
            "why": "x",
        }
    )


def verdict(result: str, en: str = "", es: str = "Bien.") -> DrillEval:
    return DrillEval.model_validate({"result": result, "feedback_en": en, "feedback_es": es})


def test_the_set_covers_skills_types_grades_and_attempts() -> None:
    cases = load_cases()
    assert 30 <= len(cases) <= 40
    assert len({c.drill.skill for c in cases}) >= 8
    assert {c.drill.type for c in cases} == {"transform", "use", "fix"}
    assert {c.grade for c in cases} == set(GRADES)
    assert sum(c.attempt == 2 for c in cases) >= 4
    # Natural answers to a `use` question that don't need the structure.
    assert any(c.grade == "correct" and c.uses_skill is False for c in cases)
    # A question is asked and shown the same way, as in a lesson.
    assert all(c.drill.instruction == c.drill.shown for c in cases if c.drill.type == "use")


def test_the_set_is_checked(tmp_path: Path) -> None:
    path = tmp_path / "cases.yaml"
    text = case().model_dump_json()
    path.write_text(f"cases: [{text}, {text}]", encoding="utf-8")
    with pytest.raises(ValueError, match="repeated ids: c"):
        load_cases(path)
    path.write_text(f"cases: [{text.replace('articles', 'pausing')}]", encoding="utf-8")
    with pytest.raises(ValueError, match="pausing"):
        load_cases(path)


def test_feedback_checks() -> None:
    praise = "Exactly!"
    good = verdict("correct", "Exactly! You used the article.")
    assert feedback_problems(case(), praise, good) == []
    assert feedback_problems(case(), praise, verdict("correct", "Correct!")) == ["praise"]
    # The first try gets a hint; the second one, the answer.
    told = verdict("incorrect", 'We say "He\u2019s a doctor".', es="")
    assert feedback_problems(case(), praise, told) == ["gives_answer", "no_spanish"]
    assert feedback_problems(case(attempt=2), praise, told) == ["no_spanish"]
    hint = verdict("incorrect", "Use a small word before the job.")
    assert feedback_problems(case(), praise, hint) == []
    assert feedback_problems(case(), praise, verdict("not_an_attempt", es="")) == []


def test_summary_separates_the_mistakes_that_hurt() -> None:
    graded = [
        Graded(case("correct", case_id="a"), 1, verdict("correct")),
        Graded(case("correct", case_id="a"), 2, verdict("partially_correct")),  # unfair
        Graded(case("incorrect", case_id="b"), 1, verdict("correct")),  # false praise
        Graded(case("incorrect", case_id="b"), 2, verdict("correct")),  # false praise
        Graded(case("incorrect", case_id="d"), 1, verdict("partially_correct"), ["no_spanish"]),
        Graded(case("correct", case_id="e"), 1, None, error="timeout"),
    ]
    s = summary(graded)
    assert (s["graded"], s["errors"], s["right"], s["accuracy"]) == (5, 1, 1, 0.2)
    assert (s["unfair"], s["false_praise"]) == (1, 2)
    assert s["unstable"] == ["a"]
    assert s["feedback_problems"] == {"no_spanish": 1}
    assert s["confusion"]["incorrect"] == {"correct": 2, "partially_correct": 1}
