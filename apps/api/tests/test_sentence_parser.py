import random

import pytest

from app.emotions import Emotion
from app.services.sentence_parser import Sentence, SentenceParser


def parse(text: str, chunk: int | None = None) -> list[tuple[str, str]]:
    """Feeds `text` in chunks (default: one char at a time) and returns (emotion, text)."""
    parser = SentenceParser()
    out: list[Sentence] = []
    size = chunk or 1
    for i in range(0, len(text), size):
        out += parser.feed(text[i : i + size])
    out += parser.flush()
    assert [s.idx for s in out] == list(range(len(out)))
    return [(s.emotion.value, s.text) for s in out]


def test_basic_tagged_sentences() -> None:
    assert parse("[happy] That sounds amazing! [curious] What did you do there?") == [
        ("happy", "That sounds amazing!"),
        ("curious", "What did you do there?"),
    ]


def test_missing_and_invalid_tags_fall_back_to_neutral() -> None:
    assert parse("Hello there. [angry] I am fine. [Happy] Great!") == [
        ("neutral", "Hello there."),
        ("neutral", "I am fine."),
        ("happy", "Great!"),
    ]


def test_made_up_tags_with_a_close_emotion_use_it() -> None:
    assert parse("[friendly] Hi! [apologizing] Sorry about that. [sympathetic] I get it.") == [
        ("happy", "Hi!"),
        ("sad", "Sorry about that."),
        ("encouraging", "I get it."),
    ]


def test_tag_without_space_and_tag_mid_sentence() -> None:
    assert parse("[happy]Wow![surprised]Really? [curious] Tell me [laughing] haha") == [
        ("happy", "Wow!"),
        ("surprised", "Really?"),
        ("curious", "Tell me"),
        ("laughing", "haha"),
    ]


def test_abbreviations_and_decimals_do_not_split() -> None:
    text = "[explaining] Dr. Smith said it costs 3.5 dollars, e.g. a coffee. [curious] Right?"
    assert parse(text) == [
        ("explaining", "Dr. Smith said it costs 3.5 dollars, e.g. a coffee."),
        ("curious", "Right?"),
    ]


def test_repeated_punctuation_ellipsis_and_quotes() -> None:
    assert parse('[surprised] No way!! [thinking] Hmm... [happy] She said "yes." Cool…') == [
        ("surprised", "No way!!"),
        ("thinking", "Hmm..."),
        ("happy", 'She said "yes."'),
        ("neutral", "Cool…"),
    ]


def test_markdown_is_stripped_and_empty_sentences_skipped() -> None:
    assert parse("[happy] **Great** job! [sad]   [curious] *Why*?") == [
        ("happy", "Great job!"),
        ("curious", "Why?"),
    ]


def test_sentence_is_emitted_before_the_stream_ends() -> None:
    parser = SentenceParser()
    assert parser.feed("[happy] Hi there!") == []  # can't know yet if "!" ends it
    first = parser.feed(" [cur")
    assert [(s.emotion, s.text) for s in first] == [(Emotion.HAPPY, "Hi there!")]
    assert parser.feed("ious] How are") == []
    assert [s.text for s in parser.feed(" you? ")] == ["How are you?"]
    assert parser.flush() == []


def test_unclosed_bracket_is_treated_as_text() -> None:
    assert parse("[happy] I scored [10 out of ten") == [("happy", "I scored [10 out of ten")]
    assert parse("[" + "x" * 40 + "] ok.") == [("neutral", "[" + "x" * 40 + "] ok.")]


@pytest.mark.parametrize("seed", range(20))
def test_chunking_does_not_change_the_result(seed: int) -> None:
    text = (
        "[happy] Oh nice, Mr. Lee! [curious]Where did you go? [explaining] It's 2.5 km away... "
        "[encouraging] You're doing great! [confused] Wait, what?! [neutral] Okay."
    )
    expected = parse(text)
    rng = random.Random(seed)
    parser = SentenceParser()
    out: list[Sentence] = []
    i = 0
    while i < len(text):
        step = rng.randint(1, 12)
        out += parser.feed(text[i : i + step])
        i += step
    out += parser.flush()
    assert [(s.emotion.value, s.text) for s in out] == expected
    assert len(expected) == 6


def test_tagged_form() -> None:
    assert Sentence(0, "Hi!", Emotion.HAPPY).tagged == "[happy] Hi!"


def test_emoji_are_dropped() -> None:
    text = "[happy] That's great 😊👍! [curious] And you? ❤️"
    assert parse(text) == [
        ("happy", "That's great!"),
        ("curious", "And you?"),
    ]
