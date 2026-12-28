"""A folder with told stories, and the podcast feed of it."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote

from .directing import Passage
from .sound import to_mp3
from .telling import Told
from .text import CREDIT, Story

ITUNES = "http://www.itunes.com/dtds/podcast-1.0.dtd"
FEED = "feed.xml"


def file_name(title: str) -> str:
    """ "The Tale of Benjamin Bunny" as "the-tale-of-benjamin-bunny"."""
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower().replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:80] or "story"


def can_write(folder: Path) -> None:
    """Raise OSError if not. Better now than after the work of a night."""
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=folder):
        pass


def name_for(folder: Path, story: Story) -> str:
    """A name that no other story in the folder has. The same story told again replaces the old one."""
    base = file_name(story.title)
    names = [base] + ([f"{base}-by-{file_name(story.author)}"] if story.author else [])
    names += [f"{base}-{number}" for number in range(2, 1000)]
    for name in names:
        about = folder / f"{name}.json"
        if not about.exists():
            return name
        there = json.loads(about.read_text(encoding="utf-8"))
        if (there["title"], there["author"]) == (story.title, story.author):
            return name
    raise RuntimeError(f'Too many stories are called "{story.title}"')


def script(passages: list[Passage]) -> str:
    """The directions, to read."""
    return "\n".join(
        f"[pause {p.pause:g}] {{{p.mood}}}{' [hold after]' if p.hold else ''}\n{p.text}\n" for p in passages
    )


def _left_out(story: Story) -> str:
    """So that somebody can see whether a part of the story is there."""
    if not story.left_out:
        return ""
    return "\n----- Left out of the book, not read:\n\n" + "\n\n".join(story.left_out) + "\n"


def _write(path: Path, text: str) -> None:
    """At once, so that nobody reads half a file."""
    new = path.with_name(f".{path.name}.new")
    new.write_text(text, encoding="utf-8")
    os.replace(new, path)


def add(folder: Path, name: str, story: Story, told: Told) -> Path:
    """Put a told story into the folder. One with the same name is replaced."""
    path = folder / f"{name}.mp3"
    new = folder / f".{name}.new"
    tags = {"title": story.title or name, "artist": story.author, "comment": f"{CREDIT} (AI-generated voice)"}
    try:
        to_mp3(told.sound, new, tags)
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)
    credits = next(index for index, s in enumerate(story.sentences) if s.text.startswith(CREDIT))
    opening = " ".join(s.text for s in story.sentences[credits + 1 :])
    _write(folder / f"{name}.script.txt", script(told.passages) + _left_out(story))
    about = {
        "title": story.title or name,
        "author": story.author,
        "opening": opening[:300],
        "seconds": told.seconds,
        "added": datetime.now(UTC).isoformat(timespec="seconds"),
        "doubts": told.doubts,
    }
    _write(folder / f"{name}.json", json.dumps(about, indent=2, ensure_ascii=False) + "\n")
    return path


def write_feed(folder: Path, address: str, show: str) -> int:
    """Write the podcast feed of all stories in the folder. `address` is where the folder is on the web."""
    ET.register_namespace("itunes", ITUNES)
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = show
    ET.SubElement(channel, "link").text = address
    ET.SubElement(channel, "description").text = f"Stories told at home. {CREDIT}, an AI-generated voice."
    ET.SubElement(channel, "language").text = "en"
    ET.SubElement(channel, f"{{{ITUNES}}}block").text = "Yes"  # not for podcast directories
    stories = [
        (path, json.loads(path.read_text(encoding="utf-8")))
        for path in folder.glob("*.json")
        if path.with_suffix(".mp3").exists()
    ]
    titles = Counter(file_name(about["title"]) for _, about in stories)
    for path, about in sorted(stories, key=lambda s: (s[1]["added"], s[0].name), reverse=True):
        sound = path.with_suffix(".mp3")
        url = f"{address.rstrip('/')}/{quote(sound.name)}"
        by = f"By {about['author']}. " if about["author"] else ""
        item = ET.SubElement(channel, "item")
        # The integration takes two stories with the same title for one.
        twin = titles[file_name(about["title"])] > 1 and about["author"]
        ET.SubElement(item, "title").text = about["title"] + (f", by {about['author']}" if twin else "")
        ET.SubElement(item, "description").text = f"{by}{about['opening']} ({CREDIT}, an AI-generated voice.)"
        ET.SubElement(item, "enclosure", {"url": url, "length": str(sound.stat().st_size), "type": "audio/mpeg"})
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = path.stem
        ET.SubElement(item, "pubDate").text = format_datetime(datetime.fromisoformat(about["added"]))
        ET.SubElement(item, f"{{{ITUNES}}}duration").text = str(about["seconds"])
    ET.indent(rss)
    _write(folder / FEED, '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(rss, encoding="unicode") + "\n")
    return len(stories)
