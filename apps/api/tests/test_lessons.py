"""Lesson mode (PLAN_V2.md, section 6): skill choice, spaced review (Leitner), the
lesson plan, the drill state machine and a whole lesson over the WebSocket."""

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from app.main import create_app
from app.models import ErrorRecord, LessonSession, SkillReview, SkillState
from app.services.container import Container, build_container
from app.services.lessons import (
    COULD_NOT_GRADE,
    MOVE_ON,
    OFF_TASK_NOTE,
    TRY_AGAIN,
    WARMUP_OVER_NOTE,
    WRAP_UP_NOTE,
    Ask,
    Attempt,
    DrillEval,
    DrillEvaluator,
    Example,
    Lesson,
    LessonPlan,
    LessonTarget,
    Say,
    choose_skills,
    demoted,
    fit_plan,
    lesson_examples,
    lesson_passed,
    load_praise,
    load_starter,
    next_review,
    praise_phrases,
    starter_skills,
    teachable,
)
from app.services.scenarios import levels
from app.ws.analysis import VERBATIM_PROMPT
from tests.fakes import FakeProvider, FakeSTT, FakeTTS, make_client, make_settings

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
DAYS = [1, 3, 7, 14, 30]
GREETING = "[happy] Hey there! [curious] What did you do this weekend?"


def state(skill: str, score: float, n: int = 5, area: str = "grammar") -> SkillState:
    return SkillState(user_id="local", skill=skill, area=area, score=score, n_observations=n)


def review(skill: str, box: int, due: datetime) -> SkillReview:
    return SkillReview(user_id="local", skill=skill, box=box, next_due=due, last_result="passed")


def error(skill: str, original: str, correction: str = "fixed") -> ErrorRecord:
    return ErrorRecord(
        session_id="s",
        turn_id=1,
        area="grammar",
        skill=skill,
        original=original,
        correction=correction,
        explanation_es="porque sí",
        severity=1,
    )


# --- skill choice ------------------------------------------------------------------


def test_the_weakest_skill_with_enough_data_comes_first() -> None:
    states = [
        state("articles", 0.40),
        state("prepositions", 0.20),
        state("word_choice", 0.10, area="vocabulary", n=2),  # not enough observations
        state("unnatural_phrasing", 0.05, area="fluency"),  # nothing to teach
        state("other_grammar", 0.05),
    ]
    [choice] = choose_skills(states, [], NOW, 1)
    assert (choice.skill, choice.reason, choice.score) == ("prepositions", "weakest", 0.2)


def test_a_due_review_comes_before_a_lower_score() -> None:
    states = [state("articles", 0.60), state("prepositions", 0.20), state("verb_tense", 0.30)]
    reviews = [
        review("articles", 2, NOW - timedelta(hours=1)),  # due
        review("prepositions", 3, NOW + timedelta(days=2)),  # reviewed, due later
    ]
    chosen = choose_skills(states, reviews, NOW, 3)
    assert [(c.skill, c.reason) for c in chosen] == [
        ("articles", "due"),
        ("verb_tense", "weakest"),  # never reviewed
        ("prepositions", "weakest"),  # its review is not due yet
    ]
    assert chosen[2].next_due == NOW + timedelta(days=2)


def test_naive_review_dates_from_sqlite_are_utc() -> None:
    naive_due = (NOW - timedelta(minutes=5)).replace(tzinfo=None)
    states = [state("articles", 0.6), state("prepositions", 0.2)]
    [choice] = choose_skills(states, [review("articles", 1, naive_due)], NOW, 1)
    assert (choice.skill, choice.reason) == ("articles", "due")


def test_a_new_learner_gets_typical_errors_in_order() -> None:
    chosen = choose_skills([state("articles", 0.3, n=1)], [], NOW, 2, starter=["a", "b", "c"])
    assert [(c.skill, c.reason, c.score) for c in chosen] == [
        ("a", "starter", None),
        ("b", "starter", None),
    ]


def test_starter_skills_fill_in_and_their_due_reviews_go_first() -> None:
    states = [state("articles", 0.3)]
    reviews = [review("questions", 2, NOW - timedelta(days=1))]
    starter = ["articles", "prepositions", "questions"]
    chosen = choose_skills(states, reviews, NOW, 2, starter=starter)
    assert [(c.skill, c.reason) for c in chosen] == [
        ("articles", "weakest"),
        ("questions", "starter"),
    ]


def test_the_starter_list_loads_and_only_has_teachable_skills() -> None:
    found = load_starter()
    assert list(found)[:2] == ["prepositions", "missing_subject"]
    assert all(teachable(s) for s in found)
    assert all(1 <= len(s.examples) <= 3 for s in found.values())


def test_the_starter_list_rejects_duplicates_and_unknown_skills(tmp_path: Path) -> None:
    example = "{original: a, correction: b, explanation_es: c}"
    path = tmp_path / "starter.yaml"
    path.write_text(
        f"skills:\n  - {{skill: articles, examples: [{example}]}}\n"
        f"  - {{skill: articles, examples: [{example}]}}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="listed twice"):
        load_starter(path)
    path.write_text(f"skills:\n  - {{skill: idioms_x, examples: [{example}]}}\n", "utf-8")
    with pytest.raises(ValueError, match="not a grammar or vocabulary skill"):
        load_starter(path)


def test_examples_are_the_learners_most_recent_distinct_errors() -> None:
    errors = [
        error("articles", "She is teacher"),
        error("prepositions", "good in cooking"),
        error("articles", "The life is hard"),
        error("articles", "she is teacher"),  # the same sentence again
        error("articles", "I play the soccer"),
        error("articles", "I have car"),
    ]
    examples, own = lesson_examples("articles", errors)
    assert own is True
    assert [e.original for e in examples] == ["I have car", "I play the soccer", "she is teacher"]


def test_without_errors_of_their_own_the_typical_ones_are_used() -> None:
    examples, own = lesson_examples("prepositions", [error("articles", "x")])
    assert own is False
    assert examples == starter_skills()["prepositions"].examples
    assert lesson_examples("conditionals", []) == ([], False)


# --- spaced review (Leitner) -----------------------------------------------------------


def test_a_lesson_passes_with_80_percent_right_and_a_clean_warm_up() -> None:
    five = ["correct"] * 4 + ["incorrect"]
    assert lesson_passed(five, 0, 0.8)
    assert not lesson_passed(["correct"] * 3 + ["partially_correct"], 0, 0.8)  # 75 %
    assert not lesson_passed(["correct"] * 4, 1, 0.8)  # an error in the warm-up
    assert not lesson_passed([], 0, 0.8)


def test_boxes_go_up_one_at_a_time_and_back_to_one() -> None:
    assert next_review(None, True, NOW, DAYS) == (2, NOW + timedelta(days=3))
    assert next_review(None, False, NOW, DAYS) == (1, NOW + timedelta(days=1))
    assert next_review(2, True, NOW, DAYS) == (3, NOW + timedelta(days=7))
    assert next_review(4, False, NOW, DAYS) == (1, NOW + timedelta(days=1))
    assert next_review(5, True, NOW, DAYS) == (5, NOW + timedelta(days=30))  # the last box
    assert demoted(NOW, DAYS) == (1, NOW + timedelta(days=1))
    with pytest.raises(ValueError):
        next_review(1, True, NOW, [])


# --- plan and drills ---------------------------------------------------------------------


def drill(n: int, skill: str = "prepositions", kind: str = "fix") -> dict[str, str]:
    return {
        "skill": skill,
        "type": kind,
        "instruction": f"Drill {n}: fix this sentence.",
        "shown": f"Sentence {n}",
        "expected": f"Answer {n}",
    }


EXPLANATION = (
    "[explaining] Today we practice prepositions. "
    "[explaining] Many Spanish speakers say depends of, but we say depends on. "
    "[happy] Now let's practice."
)


def plan_dict(drills: int = 4, skill: str = "prepositions") -> dict[str, Any]:
    return {
        "skills": [{"skill": skill, "title_es": "Preposiciones", "rule_es": "Van fijas."}],
        "explanation": EXPLANATION,
        "drills": [drill(n, skill) for n in range(1, drills + 1)],
    }


def test_the_plan_is_fitted_to_the_lessons_skills_and_drills() -> None:
    raw = plan_dict(drills=6)
    raw["drills"][1]["skill"] = "articles"  # not taught in this lesson
    fitted = fit_plan(LessonPlan.model_validate(raw), ["prepositions"], 4)
    assert len(fitted.drills) == 4
    assert {d.skill for d in fitted.drills} == {"prepositions"}
    with pytest.raises(ValueError, match="no rule card"):
        fit_plan(LessonPlan.model_validate(raw), ["prepositions", "articles"], 4)


def test_plan_skill_ids_are_matched_loosely_then_in_order() -> None:
    raw = plan_dict()
    raw["skills"][0]["skill"] = "Prepositions"
    raw["drills"][0]["skill"] = "PREPOSITIONS"
    fitted = fit_plan(LessonPlan.model_validate(raw), ["prepositions"], 4)
    assert fitted.skills[0].skill == "prepositions" and fitted.drills[0].skill == "prepositions"
    # Seen with the real model: a rule card under another name.
    raw["skills"][0]["skill"] = "word collocations"
    fitted = fit_plan(LessonPlan.model_validate(raw), ["collocations"], 4)
    assert fitted.skills[0].skill == "collocations"
    assert {d.skill for d in fitted.drills} == {"collocations"}


def test_the_screen_never_gives_a_drills_answer_away() -> None:
    raw = plan_dict()
    # Seen with the real model: the blank filled in brackets.
    raw["drills"][0] |= {
        "type": "use",
        "shown": "It depends [on] the weather.",
        "expected": "on",
    }
    raw["drills"][1] |= {
        "instruction": "Say it in the past: I go.",
        "shown": "I went.",
        "expected": "I went.",
    }
    raw["drills"][2] |= {"shown": "He don't like it.", "expected": "He doesn't like it."}
    shown = [d.shown for d in fit_plan(LessonPlan.model_validate(raw), ["prepositions"], 4).drills]
    assert shown[:3] == [
        "It depends ___ the weather.",
        "Say it in the past: I go.",
        "He don't like it.",
    ]


def test_aria_says_the_task_then_the_sentence_as_a_quote() -> None:
    raw = plan_dict()
    # Seen with the real model: the sentence inside the instruction.
    raw["drills"][0] |= {
        "instruction": "Fix this sentence that has a word you do not need: Please go back home.",
        "shown": "Please go back home.",
    }
    raw["drills"][1] |= {"instruction": "He go to work.", "shown": "He go to work."}
    raw["drills"][2] |= {
        "type": "use",
        "instruction": "What did you do last Saturday?",
        "shown": "What did you do last Saturday?",
    }
    fitted = fit_plan(LessonPlan.model_validate(raw), ["prepositions"], 4)
    tasks = [d.instruction for d in fitted.drills]
    assert tasks[:3] == [
        "Fix this sentence that has a word you do not need.",
        "Fix this sentence.",  # nothing left but the sentence: a plain task
        "What did you do last Saturday?",  # a question stays whole
    ]
    lsn = Lesson([target()], warmup_s=0, drills=4, started_at=NOW, plan=fitted, skip=True)
    lsn.start_explanation(NOW)
    lsn.explanation_done(NOW)
    assert lsn.repeat_line() == (
        "[explaining] Sure, here it is again. [explaining] Fix this sentence that has a "
        'word you do not need. [explaining] "Please go back home."'
    )
    lsn.drill_idx = 2
    assert lsn.repeat_line() == (
        "[explaining] Sure, here it is again. [explaining] What did you do last Saturday?"
    )
    assert Lesson([target()], warmup_s=0, drills=4, started_at=NOW).repeat_line() is None


def target(skill: str = "prepositions", own: bool = True) -> LessonTarget:
    examples = [Example(original="depends of", correction="depends on", explanation_es="x")]
    return LessonTarget(skill, "grammar", "weakest", 0.3, examples, own)


def lesson(drills: int = 4, **kw: Any) -> Lesson:
    return Lesson(
        [target()],
        warmup_s=180,
        drills=drills,
        started_at=NOW,
        plan=LessonPlan.model_validate(plan_dict(drills)),
        **kw,
    )


def graded(result: str, en: str = "Feedback.", es: str = "Comentario.") -> DrillEval:
    return DrillEval.model_validate(
        {"result": result, "uses_skill": result == "correct", "feedback_en": en, "feedback_es": es}
    )


def texts(segments: list[Any]) -> list[str]:
    return [s.text if isinstance(s, Say) else f"ASK {s.note}" for s in segments]


def test_the_warm_up_ends_on_time_or_when_skipped_but_only_with_a_plan() -> None:
    lsn = lesson()
    assert not lsn.warmup_over(NOW + timedelta(seconds=179))
    assert lsn.warmup_over(NOW + timedelta(seconds=180))
    lsn.plan = None
    assert not lsn.warmup_over(NOW + timedelta(hours=1))  # the chat just goes on
    skipped = lesson(skip=True)
    assert skipped.warmup_over(NOW)


def test_the_explanation_reply_reacts_explains_and_gives_the_first_drill() -> None:
    lsn = lesson()
    segments = lsn.start_explanation(NOW + timedelta(seconds=181))
    assert segments == [
        Ask(WARMUP_OVER_NOTE),
        Say(EXPLANATION),
        Say(
            "[explaining] First one. [explaining] Drill 1: fix this sentence. "
            '[explaining] "Sentence 1"'
        ),
    ]
    assert lsn.phase == "explanation" and lsn.answers_are_drills
    assert lsn.explanation_done(NOW + timedelta(seconds=200))
    assert lsn.phase == "practice"
    assert not lsn.explanation_done(NOW)  # only once
    assert lsn.timings == {"warmup": 0.0, "explanation": 181.0, "practice": 200.0}
    # Skipped: no reaction to the warm-up, straight to the explanation.
    assert lesson(skip=True).start_explanation(NOW)[0] == Say(EXPLANATION)


def test_drills_get_feedback_one_more_try_and_a_wrap_up() -> None:
    lsn = lesson(phase="practice")
    assert texts(lsn.advance(graded("correct", "Great!"), "a1", NOW)) == [
        "[happy] Great!",
        '[explaining] Next one. [explaining] Drill 2: fix this sentence. [explaining] "Sentence 2"',
    ]
    assert texts(lsn.advance(graded("incorrect", "Use on."), "a2", NOW)) == [
        f"[encouraging] Use on. {TRY_AGAIN}"
    ]
    assert lsn.attempt == 2
    assert texts(lsn.advance(graded("partially_correct", "It's on."), "a2b", NOW)) == [
        "[encouraging] It's on.",
        '[explaining] Next one. [explaining] Drill 3: fix this sentence. [explaining] "Sentence 3"',
    ]
    assert texts(lsn.advance(graded("correct", "Yes!"), "a3", NOW))[1].startswith(
        "[explaining] Last one."
    )
    segments = lsn.advance(graded("correct", "Perfect!"), "a4", NOW)
    assert texts(segments) == ["[happy] Perfect!", f"ASK {WRAP_UP_NOTE.format(right=3, total=4)}"]
    assert lsn.phase == "wrap_up" and lsn.closing and not lsn.answers_are_drills
    assert lsn.first_results == ["correct", "incorrect", "correct", "correct"]
    assert [(a.n, a.attempt, a.result) for a in lsn.attempts] == [
        (1, 1, "correct"),
        (2, 1, "incorrect"),
        (2, 2, "partially_correct"),
        (3, 1, "correct"),
        (4, 1, "correct"),
    ]


def test_an_answer_that_is_no_attempt_gets_the_drill_again_then_moves_on() -> None:
    lsn = lesson(phase="practice")
    first = lsn.advance(graded("not_an_attempt", ""), "can you repeat?", NOW)
    assert first == [Ask(OFF_TASK_NOTE.format(instruction="Drill 1: fix this sentence."))]
    assert lsn.attempts == [] and lsn.drill_idx == 0
    second = lsn.advance(graded("not_an_attempt", ""), "no sé", NOW)
    assert texts(second) == [
        MOVE_ON,
        '[explaining] Next one. [explaining] Drill 2: fix this sentence. [explaining] "Sentence 2"',
    ]
    assert lsn.first_results == ["incorrect"]


def test_a_failed_grade_asks_to_say_it_again_without_counting_a_try() -> None:
    lsn = lesson(phase="practice")
    assert lsn.advance(None, "whatever", NOW) == [Say(COULD_NOT_GRADE)]
    assert (lsn.drill_idx, lsn.attempt, lsn.attempts) == (0, 1, [])


def test_each_phase_renders_its_prompt() -> None:
    lsn = lesson()
    assert "Today it is about prepositions" in lsn.prompt()
    lsn.start_explanation(NOW)
    practice = lsn.prompt()
    assert "Preposiciones: Van fijas." in practice
    assert 'Exercise in progress (1 of 4): "Drill 1: fix this sentence."' in practice
    lsn.phase = "wrap_up"
    lsn.first_results = ["correct", "incorrect"]
    assert "1 of 2 exercises right on the first try" in lsn.prompt()


def test_the_rule_card_uses_the_examples_the_plan_checked() -> None:
    raw = plan_dict()
    checked = {"original": "depends of", "correction": "depends on", "explanation_es": "Bien."}
    raw["skills"][0]["examples"] = [checked]
    lsn = Lesson(
        [target()], warmup_s=0, drills=4, started_at=NOW, plan=LessonPlan.model_validate(raw)
    )
    lsn.start_explanation(NOW)
    [card] = lsn.update(NOW)["explanation"]
    assert card["examples"] == [checked]
    # Without checked examples, the learner's errors as they were found.
    assert lesson().examples(target()) == target().examples


def test_the_update_shows_the_card_and_the_drill_only_when_due() -> None:
    lsn = lesson()
    warmup = lsn.update(NOW + timedelta(seconds=60))
    assert warmup["phase"] == "warmup" and warmup["warmup_left_s"] == 120
    assert warmup["explanation"] is None and warmup["drill"] is None and warmup["ready"]
    lsn.start_explanation(NOW)
    explaining = lsn.update(NOW)
    [card] = explaining["explanation"]
    assert card["title_es"] == "Preposiciones" and card["own_examples"] is True
    assert card["examples"][0]["original"] == "depends of"
    assert explaining["drill"] == {
        "n": 1,
        "skill": "prepositions",
        "type": "fix",
        "shown": "Sentence 1",
        "instruction": "Drill 1: fix this sentence.",
        "task_es": "",
        "attempt": 1,
    }


def test_a_stored_lesson_continues_where_it_was() -> None:
    lsn = lesson(phase="explanation")
    lsn.advance(graded("incorrect"), "a1", NOW)
    row = lsn.to_row(LessonSession(session_id="s", target_skills="", created_at=NOW))
    back = Lesson.from_row(row, warmup_s=180, drills=4)
    assert back.phase == "practice"  # cut off while explaining: the practice goes on
    assert (back.drill_idx, back.attempt) == (0, 2)
    assert back.first_results == ["incorrect"] and back.attempts == lsn.attempts
    assert back.plan == lsn.plan and back.targets == lsn.targets
    assert row.target_skills == "prepositions"


async def test_the_evaluator_gets_the_drill_and_the_attempt() -> None:
    provider = FakeProvider(json_replies=[graded("correct").model_dump_json()])
    client, _ = make_client(provider, purpose="drill_eval")
    evaluator = DrillEvaluator(client)
    plan_drill = LessonPlan.model_validate(plan_dict()).drills[0]
    level = levels()["B1"]
    result = await evaluator.evaluate(plan_drill, "It depends on", 2, level, praise="Exactly!")
    assert result.result == "correct"
    system, user = provider.calls[0]
    assert 'start with exactly "Exactly!"' in system["content"]
    assert "This is attempt 2 of 2" in system["content"]
    assert "say the right answer" in system["content"]
    assert user["content"] == 'Learner\'s answer: "It depends on"'
    # Nothing said: no attempt, and no model call.
    assert (await evaluator.evaluate(plan_drill, "  ", 1, level)).result == "not_an_attempt"
    assert len(provider.calls) == 1


async def test_feedback_cut_short_is_asked_for_again() -> None:
    cut = graded("incorrect", "You used ", "").model_dump_json()
    provider = FakeProvider(json_replies=[cut, graded("incorrect").model_dump_json()])
    client, _ = make_client(provider, purpose="drill_eval")
    plan_drill = LessonPlan.model_validate(plan_dict()).drills[0]
    result = await DrillEvaluator(client).evaluate(plan_drill, "It depends of", 1, levels()["B1"])
    assert result.feedback_en == "Feedback." and len(provider.calls) == 2


def test_praise_is_simple_and_varied() -> None:
    phrases = load_praise()
    assert "Exactly!" in phrases and "That's right!" in phrases
    assert not any("spot on" in p.lower() for p in phrases)  # an idiom: not for learners
    assert len(phrases) >= 4


def test_each_right_answer_gets_a_new_praise_until_all_were_used() -> None:
    lsn = lesson()
    said = []
    for n in range(len(praise_phrases())):
        said.append(lsn.next_praise())
        lsn.attempts.append(Attempt(n + 1, 1, "prepositions", "x", "correct", ""))
    assert sorted(said) == sorted(praise_phrases())  # no repeats
    lsn.attempts.append(Attempt(99, 1, "prepositions", "x", "incorrect", ""))
    assert lsn.next_praise() == said[0]  # a wrong answer doesn't move it; then it starts over
    # Same lesson (a resume): same order.
    assert lesson().next_praise() == said[0]


# --- over the WebSocket ------------------------------------------------------------


def evaluation(result: str, en: str = "", es: str = "Bien.") -> str:
    return graded(result, en or f"That was {result}.", es).model_dump_json()


def plan_json(**kw: Any) -> str:
    return json.dumps(plan_dict(**kw))


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider(default=GREETING)


def lesson_client(
    tmp_path: Path, provider: FakeProvider, **settings: Any
) -> Callable[[], Iterator[TestClient]]:
    def make() -> Iterator[TestClient]:
        container = build_container(
            make_settings(tmp_path, **settings), provider_factory=lambda *a, **k: provider
        )
        with TestClient(create_app(container)) as c:
            yield c

    return make


@pytest.fixture
def client(tmp_path: Path, provider: FakeProvider) -> Iterator[TestClient]:
    yield from lesson_client(tmp_path, provider, lesson_warmup_s=0)()


def container_of(client: TestClient) -> Container:
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    return container


def collect(ws: WebSocketTestSession, done: Callable[[list[dict[str, Any]]], bool]) -> list[Any]:
    """JSON messages until `done` is true for the ones so far."""
    messages: list[dict[str, Any]] = []
    while not done(messages):
        message = ws.receive()
        if message.get("text") is not None:
            messages.append(json.loads(message["text"]))
    return messages


def has(kind: str, **fields: Any) -> Callable[[list[dict[str, Any]]], bool]:
    def check(messages: list[dict[str, Any]]) -> bool:
        return any(
            m["type"] == kind and all(m.get(k) == v for k, v in fields.items()) for m in messages
        )

    return check


def both(*checks: Callable[[list[dict[str, Any]]], bool]) -> Callable[[list[Any]], bool]:
    return lambda messages: all(c(messages) for c in checks)


def start_lesson(ws: WebSocketTestSession, test: bool = False) -> tuple[str, list[Any]]:
    """Starts a lesson; returns the session id and the messages until the greeting
    ended and the plan is ready."""
    ready = ws.receive_json()
    ws.send_json({"type": "session.start", "mode": "lesson", "test": test})
    return ready["session_id"], collect(
        ws, both(has("tutor.turn_end"), has("lesson.update", ready=True))
    )


def answer(ws: WebSocketTestSession, text: str) -> list[Any]:
    ws.send_json({"type": "user.text", "text": text})
    return collect(ws, has("tutor.turn_end"))


def said(messages: list[dict[str, Any]]) -> list[str]:
    return [m["text"] for m in messages if m["type"] == "tutor.sentence"]


def last_update(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return [m for m in messages if m["type"] == "lesson.update"][-1]


def tutor_calls(provider: FakeProvider) -> list[Any]:
    return [c for c in provider.calls if c[0]["content"].startswith("You are Aria")]


def test_repeat_says_the_exercise_again_only_during_the_practice(
    client: TestClient, provider: FakeProvider
) -> None:
    provider.json_replies = [plan_json(), evaluation("correct", "Great job!")]
    with client.websocket_connect("/ws/session") as ws:
        start_lesson(ws)
        ws.send_json({"type": "lesson.repeat"})  # warm-up: nothing to repeat
        explained = answer(ws, "I went to the park.")
        assert "Sure, here it is again." not in said(explained)
        ws.send_json({"type": "lesson.repeat"})
        again = collect(ws, has("tutor.turn_end"))
        assert said(again) == [
            "Sure, here it is again.",
            "Drill 1: fix this sentence.",
            '"Sentence 1"',
        ]
        # The repeat is not an answer: the next one still answers drill 1.
        graded = answer(ws, "It depends on the weather.")
        assert said(graded)[:2] == ["Great job!", "Next one."]
        assert last_update(graded)["attempts"][0]["n"] == 1


def test_a_whole_lesson(client: TestClient, provider: FakeProvider) -> None:
    provider.json_replies = [
        plan_json(),
        evaluation("correct", "Great job!"),
        evaluation("incorrect", "Not with of."),
        evaluation("correct", "Much better!"),
        evaluation("not_an_attempt"),
        evaluation("correct", "Yes!"),
        evaluation("incorrect", "Say on."),
        evaluation("incorrect", "It's depends on."),
    ]
    with client.websocket_connect("/ws/session") as ws:
        session_id, opening = start_lesson(ws)
        first = next(m for m in opening if m["type"] == "lesson.update")
        assert first["phase"] == "warmup" and first["starter"] is True
        assert first["skills"][0]["skill"] == "prepositions"  # the first typical one
        assert "Today it is about prepositions" in tutor_calls(provider)[0][0]["content"]

        # Warm-up time is up: a short reaction, the explanation and the first drill.
        explained = answer(ws, "I went to the park.")
        assert said(explained) == [
            "Hey there!",
            "What did you do this weekend?",  # the reaction (the fake's default reply)
            "Today we practice prepositions.",
            "Many Spanish speakers say depends of, but we say depends on.",
            "Now let's practice.",
            "First one.",
            "Drill 1: fix this sentence.",
            '"Sentence 1"',
        ]
        assert [m["idx"] for m in explained if m["type"] == "tutor.sentence"] == list(range(8))
        assert tutor_calls(provider)[1][-1]["content"].endswith(WARMUP_OVER_NOTE)
        # The "plan ready" update is sent in parallel: it can arrive in this answer, still
        # in the warm-up, or after the explanation started (another copy).
        updates = [m for m in explained if m["type"] == "lesson.update"]
        explaining = next(m for m in updates if m["phase"] != "warmup")
        practicing = updates[-1]
        assert explaining["phase"] == "explanation" and explaining["explanation"]
        # Once the explanation is over, the practice starts (before the turn ends).
        assert practicing["phase"] == "practice" and practicing["drill"]["n"] == 1
        # It applies once Aria gets to the drill ("First one."), not when it arrives.
        turn = next(m["turn_id"] for m in explained if m["type"] == "tutor.sentence")
        assert practicing["starts_at"] == {"turn_id": turn, "idx": 5}

        assert said(answer(ws, "It depends on the weather.")) == [
            "Great job!",
            "Next one.",
            "Drill 2: fix this sentence.",
            '"Sentence 2"',
        ]
        retry = answer(ws, "Good of cooking.")
        assert said(retry) == ["Not with of.", "Try it again."]
        assert last_update(retry)["drill"]["attempt"] == 2
        answer(ws, "Good at cooking.")
        off_task = answer(ws, "What does fix mean?")
        assert tutor_calls(provider)[-1][-1]["content"].endswith(
            OFF_TASK_NOTE.format(instruction="Drill 3: fix this sentence.")
        )
        assert last_update(off_task)["drill"] == {
            "n": 3,
            "skill": "prepositions",
            "type": "fix",
            "shown": "Sentence 3",
            "instruction": "Drill 3: fix this sentence.",
            "task_es": "",
            "attempt": 1,
        }
        answer(ws, "Sentence three fixed.")
        answer(ws, "It's depends of.")
        wrap = answer(ws, "It depends of.")
        assert said(wrap)[0] == "It's depends on."
        assert wrap[-1]["type"] == "tutor.turn_end" and wrap[-1]["closing"] is True
        assert tutor_calls(provider)[-1][-1]["content"].endswith(
            WRAP_UP_NOTE.format(right=2, total=4)
        )
        assert last_update(wrap)["phase"] == "wrap_up"

        ws.send_json({"type": "session.end"})
        summary = collect(ws, has("session.summary"))[-1]

    part = summary["lesson"]
    assert (part["complete"], part["right"], part["done"], part["drills"]) == (True, 2, 4, 4)
    [skill] = part["skills"]
    assert skill["skill"] == "prepositions" and skill["title_es"] == "Preposiciones"
    assert skill["passed"] is False and skill["box"] == 1  # 2 of 4: back to box 1
    assert skill["score_before"] is None  # no data before this lesson
    assert [(r["n"], r["first_result"], r["result"], r["tries"]) for r in part["results"]] == [
        (1, "correct", "correct", 1),
        (2, "incorrect", "correct", 2),
        (3, "correct", "correct", 1),
        (4, "incorrect", "incorrect", 2),
    ]

    store = container_of(client).store
    row = store.get_lesson(session_id)
    assert row is not None and row.phase == "wrap_up" and row.passed is False
    assert row.first_results == "correct,incorrect,correct,incorrect"
    assert set(json.loads(row.phase_timings)) == {"warmup", "explanation", "practice", "wrap_up"}
    assert row.id is not None
    attempts = store.drill_attempts(row.id)
    assert [(a.drill_n, a.attempt_n, a.result) for a in attempts] == [
        (1, 1, "correct"),
        (2, 1, "incorrect"),
        (2, 2, "correct"),
        (3, 1, "correct"),
        (4, 1, "incorrect"),
        (4, 2, "incorrect"),
    ]
    assert attempts[1].answer == "Good of cooking." and attempts[1].feedback == "Not with of."
    # Only first tries count for the score.
    observations = store.session_observations(session_id)
    assert [o.correct for o in observations] == [True, False, True, False]
    [state_row] = store.skill_states("local")
    assert state_row.skill == "prepositions" and state_row.n_observations == 4
    assert skill["score_after"] == state_row.score == observations[-1].score_after
    [saved] = store.skill_reviews("local")
    assert (saved.box, saved.last_result) == (1, "failed")
    session = store.get_session(session_id)
    assert session is not None and session.mode == "lesson"
    purposes = {c.purpose for c in store.llm_calls_of([session_id])}
    # (and the rolling summary of older turns: a lesson has many short ones)
    assert {"tutor", "lesson_plan", "drill_eval"} <= purposes


def test_a_good_lesson_moves_the_skill_up_a_box(client: TestClient, provider: FakeProvider) -> None:
    store = container_of(client).store
    store.set_skill_review("local", "prepositions", 2, NOW - timedelta(days=1), "passed")
    provider.json_replies = [plan_json(drills=2), evaluation("correct"), evaluation("correct")]
    with client.websocket_connect("/ws/session") as ws:
        start_lesson(ws)
        answer(ws, "Hi!")
        answer(ws, "Right one.")
        answer(ws, "Right two.")
        ws.send_json({"type": "session.end"})
        summary = collect(ws, has("session.summary"))[-1]
    [skill] = summary["lesson"]["skills"]
    assert (skill["passed"], skill["box"]) == (True, 3)
    [saved] = store.skill_reviews("local")
    assert (saved.box, saved.last_result) == (3, "passed")
    due = saved.next_due.replace(tzinfo=UTC)
    assert timedelta(days=6, hours=23) < due - datetime.now(UTC) <= timedelta(days=7)


def test_a_test_lesson_leaves_the_calendar_and_scores_alone(
    client: TestClient, provider: FakeProvider
) -> None:
    provider.json_replies = [plan_json(drills=1), evaluation("correct")]
    with client.websocket_connect("/ws/session") as ws:
        start_lesson(ws, test=True)
        answer(ws, "Hi!")
        answer(ws, "Right.")
        ws.send_json({"type": "session.end"})
        summary = collect(ws, has("session.summary"))[-1]
    [skill] = summary["lesson"]["skills"]
    assert skill["passed"] is True and skill["box"] == 2  # shown, not stored
    store = container_of(client).store
    assert store.skill_reviews("local") == [] and store.skill_states("local") == []


def test_skipping_the_warm_up_goes_straight_to_the_explanation(
    tmp_path: Path, provider: FakeProvider
) -> None:
    provider.json_replies = [plan_json()]
    for client in lesson_client(tmp_path, provider, lesson_warmup_s=600)():
        with client.websocket_connect("/ws/session") as ws:
            start_lesson(ws)
            chat = answer(ws, "I went to the park.")  # still warming up
            assert said(chat) == ["Hey there!", "What did you do this weekend?"]
            ws.send_json({"type": "lesson.skip_warmup"})
            explained = collect(ws, has("tutor.turn_end"))
        assert said(explained)[0] == "Today we practice prepositions."  # no reaction first
        assert len(tutor_calls(provider)) == 2  # the greeting and the chat reply only


def test_a_plan_that_fails_keeps_the_chat_going(client: TestClient, provider: FakeProvider) -> None:
    provider.json_replies = ["not json"] * 4  # 2 tries, each with one repair attempt
    with client.websocket_connect("/ws/session") as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start", "mode": "lesson"})
        messages = collect(ws, both(has("tutor.turn_end"), has("error", code="lesson_failed")))
        assert not any(m["type"] == "lesson.update" and m["ready"] for m in messages)
        chat = answer(ws, "I went to the park.")
    assert said(chat) == ["Hey there!", "What did you do this weekend?"]


def test_drill_answers_are_transcribed_word_for_word(
    tmp_path: Path, provider: FakeProvider
) -> None:
    conversation = FakeSTT(["I went to the beach."])
    literal = FakeSTT(["um it depend of the weather"])
    container = build_container(
        make_settings(tmp_path, lesson_warmup_s=0, turn_hold_s=0),
        provider_factory=lambda *a, **k: provider,
        speech=lambda _settings: (conversation, FakeTTS()),
    )
    container.analysis_stt = literal
    provider.json_replies = [plan_json(), evaluation("incorrect", "Use on.")]
    with TestClient(create_app(container)) as client, client.websocket_connect("/ws/session") as ws:
        start_lesson(ws)
        answer(ws, "Hello!")  # the warm-up is over: explanation and first drill
        ws.send_json({"type": "user.speech_start"})
        ws.send_bytes(b"\x00\x01" * 1600)
        ws.send_json({"type": "user.speech_end", "client_ts": 0})
        reply = collect(ws, has("tutor.turn_end"))
    [heard] = [m["text"] for m in reply if m["type"] == "transcript.user"]
    assert heard == "um it depend of the weather"
    assert conversation.received == [] and literal.contexts == [VERBATIM_PROMPT]
    evaluated = provider.calls[-1]
    assert evaluated[1]["content"] == 'Learner\'s answer: "um it depend of the weather"'


def test_next_lesson_endpoint(client: TestClient) -> None:
    starter = client.get("/api/lesson/next").json()
    assert starter["starter"] is True and starter["warmup_s"] == 0 and starter["drills"] == 4
    assert starter["skills"][0]["skill"] == "prepositions"
    store = container_of(client).store
    with store._db() as db:  # seeding the profile
        db.add(state("articles", 0.25))
        db.commit()
    chosen = client.get("/api/lesson/next").json()
    assert chosen["starter"] is False
    assert chosen["skills"] == [
        {
            "skill": "articles",
            "area": "grammar",
            "reason": "weakest",
            "score": 0.25,
            "n_observations": 5,
            "next_due": None,
        }
    ]


def test_an_error_in_a_call_sends_a_reviewed_skill_back_to_box_one(client: TestClient) -> None:
    store = container_of(client).store
    store.set_skill_review("local", "articles", 4, NOW + timedelta(days=14), "passed")
    due = NOW + timedelta(days=1)
    assert store.demote_reviews("local", ["articles", "prepositions", "articles"], due) == [
        "articles"
    ]
    [saved] = store.skill_reviews("local")
    assert (saved.box, saved.last_result) == (1, "call_error")
    assert saved.next_due.replace(tzinfo=UTC) == due
