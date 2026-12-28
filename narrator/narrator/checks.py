"""Listens to a recording with a speech-to-text model and compares it with the text."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import numpy as np

from .sound import RATE, Pause, Sound, find_pause, level, levels
from .text import Sentence

GOOD = 2  # a recording that scores less is good enough
MUFFLED = -40  # dB above 4 kHz against below; a clear voice has -15 to -35
SLOWEST, FASTEST = 105, 200  # words per minute

_NUMBERS = dict(
    enumerate(
        ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"],
        1,
    )
)


@dataclass
class Heard:
    """A word that was heard, and when (seconds)."""

    word: str
    start: float
    end: float


@dataclass
class Report:
    """What is wrong with a recording. The lower the score, the better."""

    score: float = 0
    wrong: list[tuple[str, str]] = field(default_factory=list)  # (in the text, heard)
    clipped: list[tuple[str, str]] = field(default_factory=list)
    clearness: float = 0
    speed: int = 0
    pauses: list[Pause] = field(default_factory=list)  # at the paragraphs
    missed: int = 0  # paragraphs without a pause

    @property
    def good(self) -> bool:
        """Good enough to keep."""
        return self.score < GOOD

    def __str__(self) -> str:
        pauses = " ".join(f"{(end - begin) / 100:.2f}" for begin, end in self.pauses)
        return (
            f"score {self.score:.0f}, wrong {self.wrong}, clipped {self.clipped}, {self.speed} words a minute, "
            f"clearness {self.clearness:.0f} dB, pauses [{pauses}], missed {self.missed}"
        )


def words(text: str) -> list[str]:
    """The words, as they are compared."""
    found = re.findall(r"[a-z]+|\d+", text.lower().replace("'", "").replace("’", ""))
    return [_NUMBERS.get(int(word), word) if word.isdigit() else word for word in found]


def _compare(text: list[str], heard: list[str], where: list[int]) -> tuple[dict[int, int], list[tuple[str, str]]]:
    """Which word of the text is which heard one, and what differs. "Trit-trot" may be heard as "tritt rot"."""
    place: dict[int, int] = {}
    wrong = []
    for kind, a, b, c, d in SequenceMatcher(None, text, heard, False).get_opcodes():
        if kind == "equal":
            place.update({a + step: where[c + step] for step in range(b - a)})
        elif SequenceMatcher(None, "".join(text[a:b]), "".join(heard[c:d]), False).ratio() < 0.7:
            wrong.append((" ".join(text[a:b]), " ".join(heard[c:d])))
        else:
            place[a], place[b - 1] = where[c], where[d - 1]
    return place, wrong


def _clipped(
    sound: Sound, text: list[str], place: dict[int, int], heard: Sequence[Heard], listen: Callable[[Sound], list[Heard]]
) -> list[tuple[str, str]]:
    """Last words before a pause that lost their end: "Pete" for "Peter".

    In a sentence the model hears the word that belongs there. So each is listened to by itself.
    """
    loudness = levels(sound)
    out = []
    for index, at in place.items():
        word = heard[at]
        after = loudness[max(0, int(word.end * 100) - 8) : int(word.end * 100) + 25]
        pause = at == len(heard) - 1 or (len(after) > 20 and int((after < -42).sum()) >= 12)
        if len(text[index]) < 4 or not pause:
            continue
        alone = sound[max(0, int((word.start - 0.12) * RATE)) : int((word.end + 0.05) * RATE)]
        alone = np.concatenate([np.zeros(int(0.3 * RATE)), alone, np.zeros(int(0.4 * RATE))])
        last = [w for h in listen(alone) for w in words(h.word)][-1:]
        # One letter alone, or a word that is only a little different, says nothing.
        # A plural without its s is mostly heard wrong.
        if (
            last
            and 1 < len(last[0]) < len(text[index]) <= len(last[0]) + 3
            and text[index].startswith(last[0])
            and text[index] != last[0] + "s"
        ):
            out.append((text[index], last[0]))
    return out


def _clearness(sound: Sound) -> float:
    """The most muffled two seconds: the energy above 4 kHz against that below, in dB."""
    out = [0.0]
    for start in range(0, max(1, len(sound) - 2 * RATE), RATE):
        part = sound[start : start + 2 * RATE]
        if level(part) > -35:
            power = np.abs(np.fft.rfft(part * np.hanning(len(part)))) ** 2
            split = int(4000 * len(part) / RATE)
            out.append(float(10 * np.log10(power[split:].sum() / (power[:split].sum() + 1e-12) + 1e-12)))
    return min(out)


def check(sound: Sound, sentences: Sequence[Sentence], listen: Callable[[Sound], list[Heard]]) -> Report:
    """Compare a recording with its text."""
    text: list[str] = []
    paragraphs = []
    for index, sentence in enumerate(sentences):
        if index and sentence.paragraph:
            paragraphs.append(len(text))
        text += words(sentence.text)
    heard = listen(sound)
    spoken = [(word, at) for at, h in enumerate(heard) for word in words(h.word)]
    if not spoken:
        return Report(score=2 * len(text) + GOOD, wrong=[(" ".join(text), "")], missed=len(paragraphs))
    place, wrong = _compare(text, [word for word, _ in spoken], [at for _, at in spoken])
    report = Report(wrong=wrong, clipped=_clipped(sound, text, place, heard, listen), clearness=_clearness(sound))
    report.speed = round(len(text) / (len(sound) / RATE) * 60)

    loudness = levels(sound)
    for index in paragraphs:
        before, after = place.get(index - 1), place.get(index)
        pause = None
        if before is not None or after is not None:
            start = heard[before].end - 0.35 if before is not None else heard[after].start - 0.8
            end = heard[after].start + 0.25 if after is not None else heard[before].end + 0.8
            pause = find_pause(loudness, start, end)
        if pause:
            report.pauses.append(pause)
        else:
            report.missed += 1

    report.score = 2 * sum(max(len(a.split()), len(b.split())) for a, b in wrong) + 2 * len(report.clipped)
    report.score += 2 * (report.clearness < MUFFLED) + report.missed + sum(b - a < 45 for a, b in report.pauses)
    report.score += len(text) > 25 and not SLOWEST < report.speed < FASTEST  # titles are read slowly
    return report
