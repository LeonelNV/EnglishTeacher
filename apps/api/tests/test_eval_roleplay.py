"""The roleplay evaluation (scripts/eval_roleplay.py): the set, the scoring and one
scripted run with fake models."""

import json
from pathlib import Path

import pytest

from app.services.container import build_container
from app.services.roleplay import TWIST_NOTE, WRAP_UP_NOTE
from scripts.eval_roleplay import (
    Line,
    LineResult,
    Pacer,
    Script,
    load_scripts,
    note_kind,
    play,
    score_goals,
    transcript,
)
from tests.fakes import FakeProvider, make_settings


def test_the_set_covers_every_scene_and_goal() -> None:
    scripts = load_scripts()
    assert len(scripts) == 24
    assert all(any(not line.goals for line in s.lines[:-1]) for s in scripts)  # traps
    played = sorted((s.scenario, lvl) for s in scripts for lvl in s.levels)
    assert len(played) == len(set(played)) == 32  # every scene at every level, once


def test_the_set_is_checked_against_the_scenes(tmp_path: Path) -> None:
    def write(lines: str, levels: str = "[B1]") -> Path:
        path = tmp_path / "s.yaml"
        body = f"runs:\n  - scenario: cafe\n    levels: {levels}\n    lines:\n{lines}"
        path.write_text(body, encoding="utf-8")
        return path

    goals = ["order_coffee", "change_order", "order_food", "ask_price"]
    lines = "".join(f"      - {{text: x, goals: [{g}]}}\n" for g in goals)
    bye = "      - {text: bye, goals: []}\n"
    with pytest.raises(ValueError, match="line after the last goal"):
        load_scripts(write(lines))
    with pytest.raises(ValueError, match="exactly once"):
        load_scripts(write(lines + lines + bye))
    assert len(load_scripts(write(lines + bye))) == 1
    # At A2 the cafe has 3 goals: change_order (from B1 on) is not one of them.
    with pytest.raises(ValueError, match="exactly once"):
        load_scripts(write(lines + bye, "[A2]"))
    with pytest.raises(ValueError, match="lower than the first"):
        load_scripts(write(lines + bye, "[B1, C1]"))


def line(expected: list[str], marked: list[str]) -> LineResult:
    return LineResult(text="x", expected=expected, marked=marked, reply="y")


def test_goals_are_scored_line_by_line() -> None:
    right = score_goals([line([], []), line(["a"], ["a"]), line(["b", "c"], ["b", "c"])])
    assert right.right and right.found == right.expected == 3
    late = score_goals([line(["a"], []), line([], ["a"])])
    assert not late.right
    assert late.missed == [(1, "a")] and late.false_positives == [(2, "a")]
    early = score_goals([line([], ["b"]), line(["b"], [])])
    assert early.false_positives == [(1, "b")] and early.missed == [(2, "b")]


def test_notes_are_named_in_the_transcript() -> None:
    assert note_kind(None) is None
    assert note_kind(WRAP_UP_NOTE) == "wrap_up"
    twist = note_kind(TWIST_NOTE.format(twist="The dish is sold out"))
    assert twist == "twist: The dish is sold out"
    result = LineResult("Okay.", [], [], "Oh no, it's sold out!", twist)
    text = transcript("Aria", "Hi!", [result])
    assert text.splitlines() == [
        "Aria: Hi!",
        "Learner: Okay.",
        "[Complication note: The dish is sold out]",
        "Aria: Oh no, it's sold out!",
    ]


async def test_a_scripted_run_follows_the_call(tmp_path: Path) -> None:
    provider = FakeProvider(
        default="[happy] Sure!",
        json_replies=[
            json.dumps({"met": ["order_coffee", "change_order"]}),
            json.dumps({"met": []}),
            json.dumps({"met": ["order_food", "ask_price"]}),
        ],
    )
    c = build_container(make_settings(tmp_path), provider_factory=lambda *a, **k: provider)
    script = Script(
        "cafe",
        [
            Line("A latte with oat milk.", ["order_coffee", "change_order"]),
            Line("Nice day.", []),
            Line("And a muffin. How much?", ["order_food", "ask_price"]),
            Line("Bye!", []),
        ],
    )
    opening, lines = await play(c, script, "B1", "eval-test", Pacer(0))
    assert opening == "Good morning! What can I get started for you?"
    assert [x.marked for x in lines] == [
        ["order_coffee", "change_order"],
        [],
        ["order_food", "ask_price"],
        [],
    ]
    assert lines[1].note is not None and lines[1].note.startswith("twist: ")  # half met
    assert lines[3].note == "wrap_up"  # all met
    assert score_goals(lines).right


async def test_at_a_lower_level_the_goals_it_lacks_expect_nothing(tmp_path: Path) -> None:
    provider = FakeProvider(
        default="[happy] Sure!",
        json_replies=[json.dumps({"met": g}) for g in (["order_coffee"], [], ["ask_price"], [])],
    )
    c = build_container(make_settings(tmp_path), provider_factory=lambda *a, **k: provider)
    script = Script(
        "cafe",
        [
            Line("A latte.", ["order_coffee"]),
            Line("With oat milk.", ["change_order"]),  # B1 and up
            Line("How much?", ["ask_price"]),
            Line("Bye!", []),
        ],
        ["B1", "A2"],
    )
    _, lines = await play(c, script, "A2", "eval-test", Pacer(0))
    assert [x.expected for x in lines] == [["order_coffee"], [], ["ask_price"], []]
    assert "change_order" not in json.dumps(provider.calls)  # not a goal at A2
