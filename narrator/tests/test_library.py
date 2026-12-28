import importlib.util
import json
from dataclasses import replace
from pathlib import Path

import pytest

from narrator import library
from narrator.directing import Passage
from narrator.telling import Told
from narrator.text import read

from .fakes import tone


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch):
    monkeypatch.setattr(library, "to_mp3", lambda sound, path, tags: path.write_bytes(b"mp3"))


def integration():
    """The part of the Home Assistant integration that reads feeds."""
    path = Path(__file__).parents[2] / "custom_components/bedtime_stories/stories.py"
    spec = importlib.util.spec_from_file_location("stories", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def put(folder, title, author="Ann & Bo", text="One day a dragon sat."):
    story = read(text, title, author)
    told = Told(tone(300), [Passage(story.sentences, "calm")], ["0:05 listen"])
    return library.add(folder, library.name_for(folder, story), story, told)


def test_the_integration_can_play_the_feed(tmp_path):
    put(tmp_path, "The Tale of a Cat")
    put(tmp_path, "Rain <and> Snow", author="")
    assert library.write_feed(tmp_path, "http://stories.example/our books/", "Our Own Stories") == 2
    stories = integration()
    found = {s["title"]: s for s in stories.read("Our Own Stories", (tmp_path / "feed.xml").read_bytes())}
    cat = found["The Tale of a Cat"]
    assert cat["url"] == "http://stories.example/our books/the-tale-of-a-cat.mp3"
    assert cat["seconds"] == 300
    assert "Ann & Bo" in cat["about"]
    ready = stories.prepare({"x": list(found.values())}, {"x": (4, 26)})
    assert stories.choose(ready, "dragons", [], 6)["fits"]


def test_told_again_replaces_it(tmp_path):
    put(tmp_path, "Rain")
    put(tmp_path, "Rain", text="Another day.")
    assert library.write_feed(tmp_path, "http://x", "S") == 1
    assert json.loads((tmp_path / "rain.json").read_text())["opening"] == "Another day."
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]


def test_an_odd_character_does_not_break_the_feed(tmp_path):
    put(tmp_path, "Ra\x02in", text="One\x02 day.")
    library.write_feed(tmp_path, "http://x", "S")
    assert len(integration().read("S", (tmp_path / "feed.xml").read_bytes())) == 1


def test_stories_with_the_same_title(tmp_path):
    names = [put(tmp_path, "The Fox", author=a).name for a in ("Aesop", "Bo", "Aesop", "")]
    assert names == ["the-fox.mp3", "the-fox-by-bo.mp3", "the-fox.mp3", "the-fox-2.mp3"]
    assert [put(tmp_path, t).name for t in ("雨", "雪")] == ["story.mp3", "story-by-ann-bo.mp3"]


def test_the_script_says_what_was_left_out(tmp_path):
    assert library._left_out(read("It rained.")) == ""
    story = replace(read("It rained."), left_out=["FOR NORAH"])
    assert library._left_out(story).endswith("not read:\n\nFOR NORAH\n")


def test_the_integration_sees_both_stories_with_the_same_title(tmp_path):
    put(tmp_path, "The Cat", author="Ann")
    put(tmp_path, "The Cat", author="Bob")
    library.write_feed(tmp_path, "http://x", "S")
    found = integration().read("S", (tmp_path / "feed.xml").read_bytes())
    assert {s["title"] for s in found} == {"The Cat, by Ann", "The Cat, by Bob"}


def test_a_removed_story_leaves_the_feed(tmp_path):
    put(tmp_path, "Rain").unlink()
    assert library.write_feed(tmp_path, "http://x", "S") == 0


@pytest.mark.parametrize(
    ("title", "name"),
    [("Peter's Café: Part 2", "peters-cafe-part-2"), ("../../etc/passwd", "etc-passwd"), ("雨", "story")],
)
def test_file_names(title, name):
    assert library.file_name(title) == name
