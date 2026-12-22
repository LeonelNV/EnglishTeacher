import asyncio

from app.services.speech import Part, Voice, silence, spoken_parts, synthesize_sentence
from tests.fakes import FakeTTS


def test_quotes_are_split_from_the_rest_of_the_sentence() -> None:
    assert spoken_parts('In one of our calls you said "depends of", but we say "depends on".') == [
        Part("In one of our calls you said", quote=False),
        Part("depends of", quote=True),
        Part("but we say", quote=False),
        Part("depends on", quote=True),
    ]
    assert spoken_parts("We say “good at”.") == [
        Part("We say", quote=False),
        Part("good at", quote=True),
    ]
    assert spoken_parts("Not quite, we say 'went'.") == [
        Part("Not quite, we say", quote=False),
        Part("went", quote=True),
    ]


def test_apostrophes_are_not_quotes() -> None:
    assert spoken_parts("Don't worry, it's Aria's turn.") == [
        Part("Don't worry, it's Aria's turn.", quote=False)
    ]
    assert spoken_parts("No quotes here.") == [Part("No quotes here.", quote=False)]
    assert spoken_parts('"He go home."') == [Part("He go home.", quote=True)]


def test_a_quote_is_said_slower_with_silence_around_it() -> None:
    tts = FakeTTS()
    voice = Voice(speed=0.9, pause_ms=500, quote_speed=0.8, quote_pause_ms=100)
    pcm = asyncio.run(synthesize_sentence(tts, 'You said "of", not "on".', voice, first=True))
    assert tts.spoken == ["You said", "of", "not", "on"]
    assert tts.speeds == [0.9, 0.9 * 0.8, 0.9, 0.9 * 0.8]
    gap = silence(100, tts.sample_rate)
    audio = [b"\x01\x00" * len(t) for t in tts.spoken]
    assert pcm == audio[0] + gap + audio[1] + gap + audio[2] + gap + audio[3]


def test_every_sentence_but_the_first_starts_with_a_pause() -> None:
    tts = FakeTTS()
    voice = Voice(pause_ms=500)
    first = asyncio.run(synthesize_sentence(tts, "Hi.", voice, first=True))
    later = asyncio.run(synthesize_sentence(tts, "Hi.", voice, first=False))
    assert first == b"\x01\x00" * 3
    assert later == silence(500, tts.sample_rate) + first
    assert len(silence(500, 24000)) == 24000  # half a second of 16-bit samples
