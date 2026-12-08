"""The unfinished-turn heuristic, checked against fragments from real test calls."""

import pytest

from app.services.turn_taking import looks_unfinished


@pytest.mark.parametrize(
    "text",
    [
        "Um...",
        "Well...",
        "Uh...",
        "I am...",
        "Well, I like fantasy, so right now I'm...",
        "I did something I...",
        "I need the coffee but...",
        "I went to the lake with my",
        "We played video games with my cousins and",
        "Um",
        "Well,",
        "So",
        "because I like the",
        "I think that, uh",
        "I" + chr(0x2019) + "m",  # curly apostrophe
    ],
)
def test_unfinished(text: str) -> None:
    assert looks_unfinished(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "My day is going well in my house and I'm drinking a coffee.",
        "Well, I like to read a book or maybe... I don't know.",
        "I am indeed a morning person.",
        "I think so.",
        "Yes, I am.",
        "Okay.",
        "And you?",
        "going out there",
        "the Mistborn saga from Brandon Sanderson.",
        "I'm doing well",
        "Me too!",
    ],
)
def test_finished(text: str) -> None:
    assert not looks_unfinished(text)
