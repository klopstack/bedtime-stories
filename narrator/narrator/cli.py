"""The command "narrate"."""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from . import library
from .services import Services, Settings
from .telling import tell
from .text import read

_LOGGER = logging.getLogger("narrator")


def _put_away(file: Path, folder: Path) -> None:
    to, number = folder / file.name, 2
    while to.exists():
        to = folder / f"{file.stem}-{number}{file.suffix}"
        number += 1
    file.replace(to)


def _tell(source: Path, folder: Path, services: Services, title: str = "", author: str = "") -> None:
    text = source.read_text(encoding="utf-8")
    story = read(text, title, author)
    if not story.title:  # the name of the file, then
        story = read(text, re.sub(r"[-_ ]+", " ", source.stem).strip().capitalize(), author)
    name = library.name_for(folder, story)
    if story.left_out:
        _LOGGER.info("Left out of the book: %s", " / ".join(text[:60] for text in story.left_out))
    _LOGGER.info('Telling "%s"', story.title)
    told = tell(story, services)
    path = library.add(folder, name, story, told)
    _LOGGER.info("%d:%02d in %s", told.seconds // 60, told.seconds % 60, path)
    for doubt in told.doubts:
        _LOGGER.warning("Please listen at %s", doubt)


def main(arguments: Sequence[str] | None = None) -> int:
    """Tell one story, or all in a folder."""
    parser = argparse.ArgumentParser(prog="narrate", description="Tells the stories in text files.")
    parser.add_argument("source", type=Path, help="a text file, or a folder of them; told ones go to its 'told'")
    parser.add_argument("library", type=Path, help="the folder for the MP3 files and the feed")
    parser.add_argument("--title", default="", help="for a single file without a title in it")
    parser.add_argument("--author", default="")
    parser.add_argument("--address", default="", help="where the library is on the web; writes the feed")
    parser.add_argument("--show", default="Our Own Stories", help="the name of the feed")
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    many = options.source.is_dir()
    if many and (options.title or options.author):
        parser.error("--title and --author are for a single file")
    files = sorted(options.source.glob("*.txt")) if many else [options.source]
    failed = 0
    if files:
        try:
            library.can_write(options.library)
            if many:
                library.can_write(options.source / "told")
            services = Services(Settings.from_env(os.environ))
        except (ValueError, OSError) as err:
            parser.error(str(err))
        try:
            for file in files:
                try:
                    _tell(file, options.library, services, options.title, options.author)
                    if many:
                        _put_away(file, options.source / "told")
                except Exception:  # the other stories can still be told
                    _LOGGER.exception("%s was not told", file.name)
                    failed += 1
        finally:
            services.rest()
    if options.address and options.library.is_dir():
        _LOGGER.info("%d stories in the feed", library.write_feed(options.library, options.address, options.show))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
