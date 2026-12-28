"""Tells a story: directions, recordings, checks, and the whole."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Protocol

from .checks import Heard, Report, check
from .directing import Message, Passage, direct
from .sound import RATE, NoSoundError, Sound, join
from .text import Story

_LOGGER = logging.getLogger(__name__)
TAKES = 5


class Models(Protocol):
    """What is needed of `services.Services`."""

    def ask(self, messages: list[Message]) -> str: ...
    def speak(self, text: str, instruction: str, seed: int) -> Sound: ...
    def listen(self, sound: Sound) -> list[Heard]: ...


@dataclass
class Told:
    """A told story."""

    sound: Sound
    passages: list[Passage]
    doubts: list[str] = field(default_factory=list)  # places a person should listen to

    @property
    def seconds(self) -> int:
        """How long it is."""
        return round(len(self.sound) / RATE)


def record(passages: Sequence[Passage], models: Models) -> list[tuple[Sound, Report]]:
    """The best recording of each passage. What is not good is recorded again, up to TAKES times."""
    best: dict[int, tuple[Sound, Report]] = {}
    with ThreadPoolExecutor(2) as pool:
        for take in range(TAKES):
            todo = [index for index in range(len(passages)) if index not in best or not best[index][1].good]
            if not todo:
                break
            waiting = []
            for index in todo:
                passage = passages[index]
                try:
                    sound = models.speak(passage.text, passage.instruction, 1000 * take + index + 1)
                except NoSoundError as err:
                    _LOGGER.info("Passage %d, take %d: %s", index + 1, take + 1, err)
                    continue
                waiting.append((index, sound, pool.submit(check, sound, passage.sentences, models.listen)))
            for index, sound, checked in waiting:
                report = checked.result()
                _LOGGER.info("Passage %d, take %d: %s", index + 1, take + 1, report)
                if index not in best or report.score < best[index][1].score:
                    best[index] = (sound, report)
    for index, passage in enumerate(passages):
        if index not in best:
            raise NoSoundError(f"There is no recording of: {passage.text[:60]}")
    return [best[index] for index in range(len(passages))]


def tell(story: Story, models: Models, directed: Callable[[list[Passage]], None] | None = None) -> Told:
    """Tell the story. `directed` gets the directions before the recording starts."""
    passages = direct(story.sentences, models.ask)
    if directed:
        directed(passages)
    _LOGGER.info("%d sentences in %d passages", len(story.sentences), len(passages))
    recordings = record(passages, models)
    sound, begins = join([(s, report.pauses) for s, report in recordings], [p.pause for p in passages])
    doubts = [
        f'{int(begin) // 60}:{int(begin) % 60:02d} "{passage.text[:50]}": {report}'
        for passage, begin, (_, report) in zip(passages, begins, recordings, strict=True)
        if not report.good
    ]
    return Told(sound, passages, doubts)
