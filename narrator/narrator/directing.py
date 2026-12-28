"""A language model says how the story is told. It only sees numbered sentences, so it cannot change a word."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .text import Sentence

_LOGGER = logging.getLogger(__name__)

LONGEST = 450  # characters in a passage
TRIES = 4
# Seconds of silence before a passage
PAUSE_SCENE, PAUSE_REVEAL, PAUSE_PARAGRAPH, PAUSE_SENTENCE = 1.6, 1.3, 1.0, 0.4

type Message = dict[str, str]

PROMPT = """\
You direct ONE narrator reading a story aloud to small children: a warm, animated storyteller. The story comes \
as numbered sentences; a blank line marks a new paragraph, and * * * a scene break, where a new passage must \
start. Opening credits (title, author, narrator) form one short passage of their own. Group the sentences into \
passages and write a mood for each.

Answer with one line per passage and nothing else:
first-last | same or new | mood | hold N
Example:
4-7 | same | mischievous and gleeful, as if sharing a naughty secret, then slowing with growing suspense | hold \
7

Passages: consecutive, covering every sentence once, in order. Usually 2 to 5 sentences and 150 to 400 \
characters; never over 450 characters unless it is a single sentence. Start a new passage where the mood really \
turns. Keep a speech and its "said ..." words together.
"hold N" is optional and rare (0 to 4 in a whole story): leave a beat of silence after sentence N, because it is \
a cliffhanger, a reveal, or points at something the children are about to discover ("And there, behind the door, \
was..."). Such a line belongs at the END of the passage that built up to it, never at the start of the next. \
Leave the field out everywhere else.
"new" marks a real change of scene or a jump in time (only a few in a story); otherwise "same".
Mood: 6 to 22 words, following on from the mood before and leading into the next, so feelings build and fade \
across the story. It describes the feeling and the pace, and may change once inside the passage. Sudden shocks \
only where the story has one. If a character speaks, add a light touch of that character, such as "a light touch \
of a kind, worried mother": the narrator hints at the voice and stays the same person. Never ask for shouting, \
whispering, or high or low pitch. Let the ending grow slow, soft and sleepy. Never use: evenly, steadily, \
measured, restrained, controlled, formal."""

_LINE = re.compile(
    r"(\d+)(?:\s*[-–]\s*(\d+))?\s*\|\s*(same|new)\s*\|\s*([^|]+?)(?:\s*\|\s*(?:hold\s*([\d, ]+))?)?", re.I
)


@dataclass
class Passage:
    """Sentences that are recorded in one go."""

    sentences: list[Sentence]
    mood: str
    new_scene: bool = False
    hold: bool = False  # a beat of silence after it
    pause: float = 0  # seconds of silence before it

    @property
    def text(self) -> str:
        """The words, with the paragraphs. The narrator pauses at them."""
        out = self.sentences[0].text
        for sentence in self.sentences[1:]:
            out += ("\n\n" if sentence.paragraph else " ") + sentence.text
        return out

    @property
    def instruction(self) -> str:
        """What the narrator is told."""
        return (
            f"A warm, animated storyteller reading to small children, {self.mood}. Unhurried, letting each paragraph "
            "settle, with a long, natural pause and a breath before the next."
        )


def numbered(sentences: Sequence[Sentence]) -> str:
    """The story as the model gets it."""
    out = ""
    for number, sentence in enumerate(sentences, 1):
        if number > 1 and sentence.scene:
            out += "\n* * *\n\n"
        elif number > 1 and sentence.paragraph:
            out += "\n"
        out += f"{number}. {sentence.text}\n"
    return out


def inside_speech(sentences: Sequence[Sentence]) -> set[int]:
    """After which sentences (from 0) a passage should not end, because somebody is speaking.

    A speech that is too long for one passage may be divided. Quotes that do not come in pairs in a paragraph say
    nothing: a speech over several paragraphs opens in each and closes in the last.
    """
    out: set[int] = set()
    begin = 0
    while begin < len(sentences):
        end = begin + 1
        while end < len(sentences) and not sentences[end].paragraph:
            end += 1
        speech: list[int] = []
        speaking = False
        if sum(s.text.count('"') for s in sentences[begin:end]) % 2 == 0:
            for index in range(begin, end):
                speaking ^= sentences[index].text.count('"') % 2 == 1
                if speaking or speech:
                    speech.append(index)
                if speech and not speaking:
                    if len(" ".join(sentences[i].text for i in speech)) <= LONGEST:
                        out.update(speech[:-1])
                    speech = []
        begin = end
    return out


def plan(answer: str, sentences: Sequence[Sentence]) -> tuple[list[Passage], list[str]]:
    """The passages in the model's answer, and what is wrong with them."""
    passages: list[Passage] = []
    wrong: list[str] = []
    speaking = inside_speech(sentences)
    expected = 1
    for line in filter(None, map(str.strip, answer.splitlines())):
        found = _LINE.fullmatch(line)
        if not found:
            wrong.append(f"This line is not in the format: {line[:80]}")
            continue
        first, last = int(found[1]), int(found[2] or found[1])
        if first != expected or last < first or last > len(sentences):
            wrong.append(f"Passage {first}-{last} should start at sentence {expected} and end by {len(sentences)}.")
            expected = max(expected, last + 1)
            continue
        expected = last + 1
        some = list(sentences[first - 1 : last])
        size = len(" ".join(s.text for s in some))
        if size > LONGEST and len(some) > 1:
            wrong.append(f"Passage {first}-{last} has {size} characters; split it.")
        if any(s.scene for s in some[1:]):
            wrong.append(f"A scene break falls inside passage {first}-{last}; start a new passage there.")
        if last - 1 in speaking:
            wrong.append(f"Passage {first}-{last} ends inside a speech.")
        holds = [int(number) for number in re.findall(r"\d+", found[5] or "")]
        wrong += [f"hold {n} must be the last sentence of passage {first}-{last}." for n in holds if n != last]
        mood = found[4].strip(" .")
        new_scene = found[3].lower() == "new" or some[0].scene
        passages.append(Passage(some, mood[:1].lower() + mood[1:], new_scene, bool(holds)))
    if expected != len(sentences) + 1:
        wrong.append(f"The passages stop at sentence {expected - 1}; there are {len(sentences)}.")
    return passages, wrong


def set_pauses(passages: Sequence[Passage]) -> None:
    """The silence before each passage."""
    for index, passage in enumerate(passages):
        if passage.new_scene:
            passage.pause = PAUSE_SCENE
        elif passage.sentences[0].paragraph:
            passage.pause = PAUSE_PARAGRAPH
        else:
            passage.pause = PAUSE_SENTENCE
        if index and passages[index - 1].hold:
            passage.pause = max(passage.pause, PAUSE_REVEAL)


def direct(sentences: Sequence[Sentence], ask: Callable[[list[Message]], str]) -> list[Passage]:
    """Ask the model until its answer covers the story."""
    messages = [{"role": "system", "content": PROMPT}, {"role": "user", "content": numbered(sentences)}]
    wrong: list[str] = []
    for _ in range(TRIES):
        answer = ask(messages).strip()
        passages, wrong = plan(answer, sentences)
        if not wrong:
            set_pauses(passages)
            return passages
        _LOGGER.info("The directions need another try: %s", " ".join(wrong[:5]))
        again = "Please fix these and return all lines again:\n" + "\n".join(wrong[:20])
        messages += [{"role": "assistant", "content": answer}, {"role": "user", "content": again}]
    raise RuntimeError(f"No usable directions after {TRIES} tries: {' '.join(wrong[:5])}")
