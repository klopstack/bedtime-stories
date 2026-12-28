"""From a text file to the sentences of a story. The words are never changed."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CREDIT = "Narrated with Breeze TTS 2"

_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "\ufeff": None, "\r": None})
_GUTENBERG = re.compile(r"\*\*\* ?START OF.*?\*\*\*\n(.*?)\n\*\*\* ?END OF", re.S)
_HEADER = re.compile(r"\A\s*((?:(?:Title|Author):[^\n]*\n)+)\s*\n", re.I)
# What a book has before the story, among its first blocks
_IMPRINT = re.compile(
    r"\s*(Produced by|Printed|First (published|printed|edition)|Published by|Copyright|©|\d{4}\b|All rights reserved|"
    r"Author of|By the (same )?author|Illustrated by|With (\w+ )?illustrations|E-?text prepared|Transcriber)",
    re.I,
)
_FRONT = 30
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


def _header(text: str, name: str) -> str:
    found = re.search(rf"^{name}:[ \t]*(.+)", text, re.M | re.I)
    return found[1].strip() if found else ""


def _tidy(paragraph: str) -> str:
    text = re.sub(r"_(.+?)_", r"\1", " ".join(paragraph.split()))
    text = re.sub(r"\s*(?:--+|—)\s*", " — ", text)
    text = re.sub(r"\.{4,}", "...", text).strip()
    return "The end." if text.upper().rstrip(".") == "THE END" else text


def _first_words(text: str) -> bool:
    """Whether the story begins here. Headings, publishers and years come before it in a book."""
    return len(text.split()) > 5 and not text.isupper() and re.search(r"[.!?:;—\"')]$", text) is not None


def paragraphs(raw: str, *, book: bool) -> list[tuple[str, bool]]:
    """The paragraphs, and whether each begins a scene. `book` skips what a Project Gutenberg book has around them."""
    out: list[tuple[str, bool]] = []
    scene = False
    blocks = [block for block in re.split(r"\n\s*\n", raw) if block.strip()]
    if book:
        imprint = [index for index, block in enumerate(blocks[:_FRONT]) if _IMPRINT.match(block)]
        blocks = blocks[imprint[-1] + 1 :] if imprint else blocks
    for block in blocks:
        if re.fullmatch(r"[\s*]+", block):
            scene = True
            continue
        if book and re.match(r"\s*(\[Illustration|End of (the )?Project Gutenberg)", block):
            continue
        text = _tidy(block)
        if book and not out and (re.match(r"[ \t]", block.lstrip("\n")) or not _first_words(text)):
            continue
        if book and out and not scene and not _ENDS_SENTENCE.search(out[-1][0]):  # a picture stood inside the sentence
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
    raw = raw.translate(_QUOTES)
    book = _GUTENBERG.search(raw)
    header = _HEADER.match(raw)
    if book:
        title, author = title or _header(raw, "Title"), author or _header(raw, "Author")
        raw = book[1]
    elif header:
        title, author = title or _header(header[1], "Title"), author or _header(header[1], "Author")
        raw = raw[header.end() :]
    body = paragraphs(raw, book=book is not None)
    if not body:
        raise ValueError("There is no story in this text")
    story = Story(title, author)
    if title:
        story.sentences.append(Sentence(f"{title}, by {author}." if author else f"{title}.", paragraph=True))
    story.sentences.append(Sentence(f"{CREDIT}.", paragraph=True))
    for number, (text, scene) in enumerate(body):
        for index, sentence in enumerate(split(text)):
            story.sentences.append(Sentence(sentence, index == 0, index == 0 and (scene or number == 0)))
    return story
