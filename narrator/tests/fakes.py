"""A narrator that beeps: every word is a tone of 0.3 s, and the listener knows the text from the recording."""

import numpy as np

from narrator.checks import Heard
from narrator.sound import RATE

WORD, GAP = 0.3, 0.02


def tone(seconds: float) -> np.ndarray:
    """Bright enough not to be muffled."""
    t = np.arange(int(seconds * RATE)) / RATE
    return 0.2 * np.sin(2 * np.pi * 300 * t) + 0.05 * np.sin(2 * np.pi * 6000 * t)


def quiet(seconds: float) -> np.ndarray:
    return np.random.default_rng(3).standard_normal(int(seconds * RATE)) * 0.001


def say(text: str, pause: float = 0.6) -> tuple[np.ndarray, list[Heard]]:
    """The sound of a text, with a pause at each paragraph, and its words."""
    out, heard, at = [quiet(0.1)], [], 0.1
    for number, paragraph in enumerate(text.split("\n\n")):
        if number:
            out.append(quiet(pause))
            at += pause
        for word in paragraph.split():
            out += [tone(WORD), quiet(GAP)]
            heard.append(Heard(word, at, at + WORD))
            at += WORD + GAP
    out.append(quiet(0.5))
    return np.concatenate(out), heard
