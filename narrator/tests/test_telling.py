from narrator import telling
from narrator.checks import Heard
from narrator.sound import NoSoundError
from narrator.telling import tell
from narrator.text import read

from .fakes import say

STORY = read("The cat sat.\n\nIt was very tired now.\n\n* * *\n\nThen it slept.", title="Cat")


class Models:
    """Says one passage wrong as often as it is told to."""

    def __init__(self, bad: int = 0):
        self.bad, self.takes, self.heard = bad, [], {}

    def ask(self, messages):
        return "1-2 | same | bright\n3-4 | new | calm\n5 | new | sleepy"

    def speak(self, text, instruction, seed):
        self.takes.append(text)
        if text.startswith("Then") and self.takes.count(text) <= self.bad:
            text = "Then something else entirely slept."
        sound, heard = say(text)
        self.heard[len(sound)] = heard
        return sound

    def listen(self, sound):
        return self.heard.get(len(sound), [Heard("the", 0, 1)])


def test_a_story():
    models = Models()
    told = tell(STORY, models)
    assert len(models.takes) == 3 and not told.doubts
    assert told.seconds > 6


def test_only_the_bad_passage_is_recorded_again():
    models = Models(bad=2)
    told = tell(STORY, models)
    assert len(models.takes) == 5 and not told.doubts


def test_a_take_without_sound_is_only_a_bad_take(monkeypatch):
    models = Models()
    speak, calls = models.speak, []

    def sometimes(text, instruction, seed):
        calls.append(seed)
        if len(calls) == 2:
            raise NoSoundError("nothing")
        return speak(text, instruction, seed)

    monkeypatch.setattr(models, "speak", sometimes)
    assert not tell(STORY, models).doubts
    assert len(calls) == 4


def test_what_stays_bad_is_reported_with_its_place():
    models = Models(bad=99)
    told = tell(STORY, models)
    assert len(models.takes) == 2 + telling.TAKES
    assert len(told.doubts) == 1 and "0:0" in told.doubts[0] and "Then it slept." in told.doubts[0]
