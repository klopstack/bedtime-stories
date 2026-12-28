import numpy as np
import pytest

from narrator.checks import Heard, check, words
from narrator.sound import RATE
from narrator.text import Sentence

from .fakes import quiet, say, tone

TEXT = [Sentence("He ran after Peter.", True), Sentence("Then he sat down again.", True)]


def listener(heard, alone="Peter."):
    """Hears the whole recording first, then single words."""
    answers = [heard]
    return lambda _: answers.pop() if answers else [Heard(alone, 0.3, 0.6)]


def test_a_good_recording():
    sound, heard = say("He ran after Peter.\n\nThen he sat down again.")
    report = check(sound, TEXT, listener(heard))
    assert report.good and not report.wrong and not report.clipped and not report.missed
    assert len(report.pauses) == 1


def test_a_word_that_lost_its_end():
    sound, heard = say("He ran after Peter.\n\nThen he sat down again.")
    report = check(sound, TEXT, listener(heard, "Pete."))
    assert report.clipped == [("peter", "pete")] and not report.good


@pytest.mark.parametrize(
    ("said", "wrong"),
    [
        ("He ran after Peter.\n\nThen he again.", [("sat down", "")]),
        ("He ran after Peter.\n\nand Then he sat down again.", [("", "and")]),
        ("He ran aft her Peter.\n\nThen he sat down again.", []),  # only spelled in another way
    ],
)
def test_wrong_words(said, wrong):
    sound, heard = say(said)
    report = check(sound, TEXT, listener(heard))
    assert report.wrong == wrong
    assert report.good is not bool(wrong)


def test_a_paragraph_without_a_pause():
    sound, heard = say("He ran after Peter. Then he sat down again.")
    assert check(sound, TEXT, listener(heard)).missed == 1


def test_nothing_was_heard():
    report = check(quiet(2), TEXT, lambda _: [])
    assert not report.good and report.missed == 1


def test_a_muffled_voice():
    t = np.arange(3 * RATE) / RATE
    _, heard = say("He sat.")
    text = [Sentence("He sat.", True)]
    assert check(0.3 * np.sin(2 * np.pi * 300 * t), text, listener(heard, "sat")).clearness < -40
    assert check(tone(3), text, listener(heard, "sat")).clearness > -20


def test_words():
    assert words("Trit-trot, it's Breeze TTS 2!") == ["trit", "trot", "its", "breeze", "tts", "two"]
    assert words("In 1902") == ["in", "1902"]
