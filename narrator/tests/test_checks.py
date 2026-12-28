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
    report = check(sound, TEXT, listener(heard))
    assert report.missed == 1 and not report.good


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
    assert words("1,000 and 10,000") == words("1000 and ten thousand")
    assert words("the 3rd, 12th, 20th and 21st") == words("the third, twelfth, twentieth and twenty-first")
    assert words("13, 20, 45 and 120") == words("thirteen, twenty, forty-five and one hundred and twenty")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Then he did go home", "Then he didn't go home"),
        ("She was unhappy that day", "She was happy that day"),
        ("Then he went home", "Then she went home"),
        ("It was the mother cat", "It was the other cat"),
        ("Then I can't swim", "Then I can swim"),
        ("There was a house", "There was a mouse"),
        ("There was a goat", "There was a boat"),
        ("Looking for nothing", "Looking for something"),
        ("Then his mother came", "Then his brother came"),
        ("It was possible", "It was impossible"),
        ("There were thirteen mice", "There were thirty mice"),
        ("Then grandmother came", "Then grandfather came"),
        ("There was a kitten", "There was a kitchen"),
        ("It was the night", "It was the light"),
    ],
)
def test_words_that_sound_alike_and_mean_something_else(text, said):
    sound, heard = say(said)
    assert check(sound, [Sentence(text, True)], listener(heard, "-")).wrong


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Mr. McGregor's garden", "Mr MacGregor's garden"),
        ("camomile", "chamomile"),
        ("warm and cosy", "warm and cozy"),
        ("said Dinah", "said Dina"),
        ("a hundred times", "100 times"),
        ("the neighbour travelled", "the neighbor traveled"),
        ("it was sown", "it was sewn"),
        ("then the knight", "then the night"),
    ],
)
def test_other_spellings_are_fine(text, said):
    sound, heard = say(said)
    assert not check(sound, [Sentence(text, True)], listener(heard, "-")).wrong


def test_of_two_wrong_words_the_closer_is_better():
    scores = []
    for said in ("Curtishoo he said again", "Curtis he said again"):
        sound, heard = say(said)
        scores.append(check(sound, [Sentence("Kertyschoo he said again", True)], listener(heard, "-")).score)
    assert 2 <= scores[0] < scores[1]


def test_one_pause_is_not_counted_for_two_paragraphs():
    first, a = say("He asked.\n\nNo.")
    sound = np.concatenate([first[: -int(0.5 * RATE)], say("Then he left.")[0][int(0.1 * RATE) :]])
    at = a[-1].end + 0.02
    heard = a + [Heard(w, at + i * 0.32, at + i * 0.32 + 0.3) for i, w in enumerate(["Then", "he", "left."])]
    text = [Sentence("He asked.", True), Sentence("No.", True), Sentence("Then he left.", True)]
    report = check(sound, text, listener(heard, "-"))
    assert len(report.pauses) == 1 and report.missed == 1
