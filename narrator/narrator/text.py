"""From a text file to the sentences of a story. The words are never changed."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CREDIT = "Narrated with Breeze TTS 2"

_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "\ufeff": None, "\r": None})
_GUTENBERG = re.compile(r"\*\*\* ?START OF[^\n]*?(?:\n[^\n*]*)?\*\*\*[ \t]*\n(.*?)\n[ \t]*\*\*\* ?END OF", re.S)
_HEADER = re.compile(r"\A\s*((?:(?:Title|Author):[^\n]*(?:\n\s*|\Z))+)", re.I)
_PICTURE = re.compile(r"\[Illustration\b.*?\]", re.S | re.I)
_NOT_TEXT = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")
# What stands on the first pages of a book
_IMPRINT = re.compile(
    r"\s*(Produced by|E-?text prepared|Printed (and bound )?(in|by)\b|First (published|printed)|"
    r"Published by|Copyright\b|©|\d{4}( by\b|\s*$)|All rights reserved|Author of|Illustrated by|"
    r"With \w* ?\w* ?illustrations|\[?Transcriber|Note: |[^\n]*https?://)",
    re.I,
)
_NOTES = re.compile(r"\s*Transcriber['’]?s['’]? notes?\b", re.I)
_NOTE = re.compile(r"\[Transcriber['’]?s['’]? notes?\b(?:[^\[\]]|\[[^\[\]]*\])*\]", re.I)
_HEADING = re.compile(r"(chapter|part|book)\b", re.I)
_END = re.compile(r"\s*End of (the )?Project Gutenberg", re.I)
MUCH = 150  # words that a book may have around the story, however short it is
_ENDS_SENTENCE = re.compile(r"[.!?][\"')\]]*$")
_BETWEEN_SENTENCES = re.compile(
    r"(?<!\bMr\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bSt\.)(?:(?<=[.!?])|(?<=[.!?][\"')]))\s+(?=[\"'(]?[A-Z])"
)


@dataclass
class Sentence:
    """One sentence, and what comes before it."""

    text: str
    paragraph: bool = False  # it begins a paragraph
    scene: bool = False  # it begins a scene


@dataclass
class Story:
    """The text of a story, ready to be directed."""

    title: str
    author: str
    sentences: list[Sentence] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)  # what a book has around the story


def _header(text: str, name: str) -> str:
    found = re.search(rf"^{name}:[ \t]*(.+)", text, re.M | re.I)
    return found[1].strip() if found else ""


def _tidy(paragraph: str) -> str:
    text = re.sub(r"_(.+?)_", r"\1", " ".join(paragraph.split()))
    text = re.sub(r"\s*(?:--+|—)\s*", " — ", text)
    text = re.sub(r"\.{4,}", "...", text).strip()
    return "The end." if text.upper().rstrip(".") == "THE END" else text


def _is_heading(text: str) -> bool:
    """Mostly capitals: titles, and "FREDERICK WARNE & Co."."""
    letters = [character for character in text if character.isalpha()]
    return sum(character.isupper() for character in letters) > 0.6 * len(letters)


def _is_sentence(block: str) -> bool:
    text = _tidy(block)
    return not _is_heading(text) and not _IMPRINT.match(text) and _ENDS_SENTENCE.search(text) is not None


def _is_prose(block: str) -> bool:
    """Surely a part of the story, and not a heading, a publisher or a year."""
    text = _tidy(block)
    if len(text.split()) <= 5 or _is_heading(text) or _IMPRINT.match(text):
        return False
    # A sentence goes on after a picture: "and her name was". A title ends with a name.
    return re.search(r"[.!?:;,—\"')]$", text) is not None or text.split()[-1].islower()


def _is_imprint_at_the_end(block: str) -> bool:
    text = _tidy(block)
    if text == "The end." or text.endswith(("!", "?")):
        return False
    return _is_heading(text) or _IMPRINT.match(text) is not None


def _size(blocks: list[str]) -> int:
    return sum(len(block.split()) for block in blocks)


def story_of_book(raw: str) -> tuple[list[str], list[str]]:
    """The blocks of the story in a Project Gutenberg book, and what is left out."""
    left_out = _NOTE.findall(raw)
    raw = _PICTURE.sub("\n\n", _NOTE.sub("\n\n", raw))
    blocks = [block for block in re.split(r"\n\s*\n", raw) if block.strip()]
    start = next((index for index, block in enumerate(blocks) if _is_prose(block)), None)
    if start is None:
        start = next((index for index, block in enumerate(blocks) if _is_sentence(block)), 0)
    while start and _is_sentence(blocks[start - 1]):  # a story may begin with "It rained."
        start -= 1
    end = next((index for index in range(start, len(blocks)) if _END.match(blocks[index])), len(blocks))
    for index in range(start + 1, end):  # notes at the end, and not a few pages after the beginning
        if _NOTES.match(blocks[index]) and _size(blocks[start:index]) > 2 * _size(blocks[index:end]):
            end = index
            break
    while end > start + 1 and _is_imprint_at_the_end(blocks[end - 1]):
        end -= 1
    left_out += blocks[:start] + blocks[end:]
    kept = blocks[start:end]
    if _size(left_out) > max(MUCH, _size(kept) / 3):
        raise ValueError(
            f"Only {_size(kept)} words of this book look like the story, and {_size(left_out)} do not. "
            "Please put the story alone in a text file"
        )
    return kept, [_tidy(block) for block in left_out]


def paragraphs(blocks: list[str], *, book: bool) -> list[tuple[str, bool]]:
    """The paragraphs, and whether each begins a scene. In a book a picture can stand inside a sentence."""
    out: list[tuple[str, bool]] = []
    scene = False
    for block in blocks:
        if not any(character.isalnum() for character in block):  # * * * or ---
            scene = True
            continue
        text = _tidy(block)
        before = out[-1][0] if out else ""
        unfinished = before and not (_ENDS_SENTENCE.search(before) or _is_heading(before) or _HEADING.match(before))
        if book and unfinished and not scene:
            out[-1] = (f"{out[-1][0]} {text}", out[-1][1])
            continue
        out.append((text, scene))
        scene = False
    return out


def split(paragraph: str) -> list[str]:
    """The sentences of a paragraph."""
    return _BETWEEN_SENTENCES.split(paragraph)


def read(raw: str, title: str = "", author: str = "") -> Story:
    """A story from a plain text or a Project Gutenberg file. "Title:" and "Author:" lines may come first."""
    raw, title, author = (
        _NOT_TEXT.sub(" ", text.translate(_QUOTES).replace("\f", "\n\n")) for text in (raw, title, author)
    )
    book = _GUTENBERG.search(raw)
    header = _HEADER.match(raw)
    left_out: list[str] = []
    if book:
        title, author = title or _header(raw, "Title"), author or _header(raw, "Author")
        blocks, left_out = story_of_book(book[1])
    else:
        if header:
            title, author = title or _header(header[1], "Title"), author or _header(header[1], "Author")
            raw = raw[header.end() :]
        blocks = [block for block in re.split(r"\n\s*\n", raw) if block.strip()]
    title, author = " ".join(title.split()), " ".join(author.split())
    body = paragraphs(blocks, book=book is not None)
    if not body:
        raise ValueError("There is no story in this text")
    story = Story(title, author, left_out=left_out)
    if title:
        story.sentences.append(Sentence(f"{title}, by {author}." if author else f"{title}.", paragraph=True))
    story.sentences.append(Sentence(f"{CREDIT}.", paragraph=True))
    for number, (text, scene) in enumerate(body):
        for index, sentence in enumerate(split(text)):
            story.sentences.append(Sentence(sentence, index == 0, index == 0 and (scene or number == 0)))
    return story
