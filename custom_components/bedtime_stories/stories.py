"""What is in a podcast feed, and which story to tell. Nothing in here knows Home Assistant."""

from __future__ import annotations

import random
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import yaml

PARSER = 4  # of the saved list: raise it when read() gives something else for the same feed

type Story = dict[str, Any]
type Stories = dict[str, list[Story]]

ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
NOT_A_STORY = re.compile(
    r"\b(trailers?|teasers?|previews?|introducing|big news|reel|sponsor\w*|promos?|announcements?|updates?|premium|"
    r"ad[- ]free|merch|interviews?|behind the scenes|grown[- ]?ups|coming soon|new season|feed drop|patreon|survey)\b",
    re.I,
)
NUMBERS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
# "P.2", "Part Two", "Ch. 10 & 11". The first part mostly has no number at all.
PART = re.compile(
    rf"\b(?:part|pt|p|chapter|ch)(?:\.? ?(\d+)|\.? ({'|'.join(NUMBERS)}))\b\.?(?: ?(?:&|and|-) ?(\d+)\b)?", re.I
)
ROMAN = re.compile(r"(?<=\bpart )(i{1,3}|iv|v)$", re.I)
VOLUME = re.compile(r"[\s,:-]*\bv(?:ol(?:ume)?)?\.? ?(\d+)$", re.I)
# Counts downloads and then sends on to the address in its own path. It can take 10 seconds, or not answer.
DETOUR = re.compile(r"^https?://media\.blubrry\.com/[^/]+/(?=[\w-]+(?:\.[\w-]+)+/)")
FILE_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+){2,}")
SEASONS = [  # (months in which it is fine, words)
    ((10,), re.compile(r"\b(halloween|spooky|trick or treat|haunted)\b", re.I)),
    ((12,), re.compile(r"\b(christmas|xmas|santa|hanukkah|chanukah|kwanzaa|elf|elves|reindeer|nutcracker)\b", re.I)),
    ((3, 4), re.compile(r"\beaster\b", re.I)),
    ((11,), re.compile(r"\bthanksgiving\b", re.I)),
]


def seconds(text: str | None) -> int:
    """ "1234", "20:34" or "1:02:03" in seconds; 0 when it says nothing."""
    total = 0
    for part in (text or "").strip().split(":"):
        if not re.fullmatch(r"\d+(\.\d+)?", part.strip()):
            return 0
        total = total * 60 + int(float(part))
    return total


def say(title: str) -> str:
    """The title as it is spoken: without "Ep. 12:", "(Encore)", guests, emoji and the like."""
    short = re.sub(r"[^\w\s'’‘“”\",.!?&:;|()\[\]#–—-]", " ", title)
    # "(Part 2)" matters
    short = re.sub(r"[(\[]\s*((?:part|pt|p|chapter|ch|vol|volume)\b[^)\]]*)[)\]]", r" \1", short, flags=re.I)
    short = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", "", short).strip()
    short = re.sub(r"\s*[|].*$", "", short)
    short = re.sub(r"[\s-]*\b(feat|ft|featuring|with guest)\b\.? .*$", "", short, flags=re.I)
    short = re.sub(
        r"^((encore|rerun|replay)( story| presentation)?|ep(isode)?\.?\s*#?\d+|#?\d+(?=\s*[:.]))\s*[:.–—-]+\s*",
        "",
        short,
        flags=re.I,
    )
    short = re.sub(
        r"^(encore|short story|listeners?'? ?favou?rite|(encore )?presentation)\s*[:–—-]*\s+(?=\S)",
        "",
        short,
        flags=re.I,
    )
    short = re.sub(
        r"\s*[:–—-]\s*(an? )?[\w ]*\b((sleep|bedtime) stor(y|ies)\b.*|story for kids)$|\s*[:–—-]\s*the audiobook$",
        "",
        short,
        flags=re.I,
    )
    return " ".join(short.split()).strip(" -–—:'\"‘’“”") or title


def parts(title: str) -> tuple[str, int, int, int]:
    """ "The Barn Vol.2 P.3" as ("The Barn", 2, 3, 3); the last number differs for "Ch. 10 & 11"."""
    title = ROMAN.sub(lambda m: str(("i", "ii", "iii", "iv", "v").index(m[1].lower()) + 1), title)
    found = PART.search(title)
    part = last = 1
    if found and title[: found.start()].strip(" -:,.–—"):
        title = title[: found.start()].strip(" -:,.–—")
        part = int(found[1]) if found[1] else NUMBERS.index(found[2].lower()) + 1
        last = max(part, int(found[3] or 0))
    volume = VOLUME.search(title)
    if volume and title[: volume.start()]:
        return title[: volume.start()], int(volume[1]), part, last
    return title, 1, part, last


def read(show: str, xml: bytes) -> list[Story]:
    """The stories of one feed."""
    out: list[Story] = []
    seen = set()
    for item in ET.fromstring(xml).iter("item"):
        title = " ".join((item.findtext("title") or "").split())
        sound = item.find("enclosure")
        url = sound.get("url", "") if sound is not None else ""
        if (
            not title
            or not url.startswith(("https://", "http://"))
            or NOT_A_STORY.search(title)
            or FILE_NAME.fullmatch(title)
            or (item.findtext(ITUNES + "episodeType") or "full").strip().lower() == "trailer"
            or (item.findtext(ITUNES + "explicit") or "").strip().lower() in ("yes", "true", "explicit")
        ):
            continue
        about = re.sub(r"<[^>]+>|&\w+;|https?://\S+", " ", item.findtext("description") or "")
        base, volume, part, last = parts(say(title))
        # The same story again under "Encore" is the same story.
        series = f"{show}/{re.sub('[^a-z0-9]', '', base.lower())}/{volume}"
        if (series, part) in seen:
            continue
        seen.add((series, part))
        out.append(
            {
                "show": show,
                "title": base,
                "url": DETOUR.sub("https://", url),
                "id": f"{series}/{part}",
                "about": " ".join(about.split())[:400],
                "seconds": seconds(item.findtext(ITUNES + "duration")),
                "series": series,
                "volume": volume,
                "part": part,
                "last": last,
            }
        )
    return out


def _stem(word: str) -> str:
    word = re.sub(r"'s?$", "", word)
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and re.search(r"(ss|sh|ch|x)es$", word):
        return word[:-2]
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def words(text: str) -> set[str]:
    """The words of a text, "dragons" as "dragon"."""
    found = {_stem(w) for w in re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))}
    return {w for w in found if len(w) > 1 or w.isdigit()}


# Words of the request that say nothing about the topic.
_FILLER = words(
    "a an the some any and or of with about my our your please story stories bedtime good nice new another one more "
    "for me us to in on is outer something"
)


def topic_words(topic: str) -> set[str]:
    """The words of a request that a story has to have."""
    return words(topic) - _FILLER


def _read_topics() -> dict[str, set[str]]:
    """What topics.yaml says about each word, "ponies" as "pony"."""
    topics = yaml.safe_load(Path(__file__).with_name("topics.yaml").read_text(encoding="utf-8"))
    same = {word: group for line in topics["same"] for group in [words(" ".join(line))] for word in group}
    also = {next(iter(words(topic))): words(" ".join(more)) for topic, more in topics["related"].items()}
    out = {}
    for topic in {*same, *also}:
        alike = same.get(topic, {topic})
        more = set[str]().union(*(also.get(word, ()) for word in alike))
        out[topic] = alike.union(more, *(same.get(word, ()) for word in more))
    return out


# Read once, with the module, which Home Assistant imports outside its event loop.
_RELATED = _read_topics()
# In brackets are mostly the films an actor was in: "Office Space" is not about space.
_BRACKETS = re.compile(r"[(\[][^)\]]*[)\]]?")
_NOT_ABOUT = re.compile(
    r"\b(sponsor\w*|amazon|recorded live|newsletter|subscri\w+|sign up|patreon|premium|website|donat\w+|"
    r"(our|other|another) podcasts?|"
    r"share (it|this) with all|"
    r"listen to|support(ed)? (us|by|our)|follow us|instagram|facebook|email|merch|ad[- ]free|copyright|coloring|"
    r"grown[- ]?ups|written by|narrated by|"
    r"music by|adapted by|produced by|edited by|dedicated to)\b",
    re.I,
)


def _about(text: str) -> str:
    """What the description says about the story itself."""
    # "Jon Doe stars in this tale" is not about stars.
    text = re.sub(
        r"\b((co|all|guest)[- ]?stars?|(broadway|film|movie|tv|television|stage|screen) stars?|star[- ]studded|"
        r"stars? (in|as|alongside|opposite)|starring|starred)\b",
        " ",
        _BRACKETS.sub(" ", text),
        flags=re.I,
    )
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(sentence for sentence in sentences if not _NOT_ABOUT.search(sentence))


def prepare(found: Mapping[str, Iterable[Story]], limits: Mapping[str, tuple[float, float]]) -> Stories:
    """The stories of the shows in `limits` ({show: (shortest, longest)} in minutes), ready to choose from."""
    return {
        show: [
            {
                **story,
                "fits": shortest * 60 <= story["seconds"] <= longest * 60,
                "title_words": words(story["title"]),
                "all_words": words(story["title"] + " " + _about(story["about"])),
            }
            for story in found.get(show, ())
        ]
        for show, (shortest, longest) in limits.items()
    }


def following(story: Story, stories: Stories) -> Story | None:
    """The next part, also of a later volume. What is missing from the feed is skipped."""
    name = story["series"].rsplit("/", 1)[0]
    later = [
        s
        for s in stories.get(story["show"], [])
        if (s["volume"], s["part"]) > (story["volume"], story["last"]) and s["series"].rsplit("/", 1)[0] == name
    ]
    return min(later, key=lambda s: (s["volume"], s["part"]), default=None)


def spoken(story: Story, stories: Stories) -> str:
    """The title, with the part when it has more than one."""
    if story["part"] == 1 and story["volume"] == 1 and not following(story, stories):
        return story["title"]
    volume = f", volume {story['volume']}" if story["volume"] > 1 else ""
    return f"{story['title']}{volume}, part {story['part']}"


def in_season(title: str, month: int) -> bool:
    """No Christmas in June."""
    return all(month in months or not pattern.search(title) for months, pattern in SEASONS)


def _plain(title: str) -> str:
    return re.sub(r"^(the|a|an) ", "", " ".join(re.findall(r"[a-z0-9]+", re.sub("['’]", "", title.lower()))))


def named(story: Story, topic: str) -> bool:
    """The topic is the whole title. One word is not enough: "turtles" can be more than "The Turtle Story"."""
    return len(topic_words(topic)) > 1 and _plain(story["title"]) == _plain(topic)


def matching(
    stories: Stories, topic: str, played: Sequence[str], rng: random.Random | None = None, month: int | None = None
) -> list[Story]:
    """The stories about a topic, the best first: a named one, then new ones, then those with it in the title.

    Only those of the right length, unless there are none, so that the only story about whales is found. A story with
    just this title is always there. Something scary is about Halloween
    only in its season, unless they ask for Halloween.
    """
    if not (wanted := topic_words(topic)):
        return []
    rng = rng or random.Random()
    told = {story_id: index for index, story_id in enumerate(played)}
    month = month or date.today().month
    any_season = not in_season(topic, month)
    near = [
        # With an s: "christmas" is "christma" here.
        {word} | {w for w in _RELATED.get(word, ()) if any_season or in_season(f"{w} {w}s", month)}
        for word in wanted
    ]
    for fits in (True, False):
        found: dict[str, tuple[Any, Story]] = {}
        # Of a serial only the beginning. Later volumes and parts come by "next".
        for story in (s for show in stories.values() for s in show if s["part"] == 1 and s["volume"] == 1):
            title = _plain(story["title"])
            now = any_season or in_season(story["title"], month)
            for rank, there in (
                (0, wanted <= story["title_words"]),
                (1, now and all(any(w in story["title_words"] for w in some) for some in near)),
                (2, wanted <= story["all_words"]),
                (3, now and all(any(w in story["all_words"] for w in some) for some in near)),
            ):
                if there and (story["fits"] == fits or title == _plain(topic)):
                    order = (title != _plain(topic), told.get(story["id"], -1), rank, rng.random())
                    if title not in found or order < found[title][0]:
                        found[title] = order, story
                    break
        if found:
            return [story for _, story in sorted(found.values(), key=lambda f: f[0])]
    return []


def choose(
    stories: Stories, topic: str, played: Sequence[str], month: int, rng: random.Random | None = None
) -> Story | None:
    """A story that was not told lately: the best about the topic, or any. Then every show gets the same chance."""
    rng = rng or random.Random()
    if topic_words(topic):
        return next(iter(matching(stories, topic, played, rng, month)), None)
    # Of a serial only the beginning. Later volumes and parts come by "next".
    everything = [s for show in stories.values() for s in show if s["part"] == 1 and s["volume"] == 1]
    fits = [s for s in everything if s["fits"] and in_season(s["title"], month)]
    if not fits:
        return None
    told = {story_id: index for index, story_id in enumerate(played)}
    new = [s for s in fits if s["id"] not in told]
    if not new:  # all told: the one that is longest ago
        return min(fits, key=lambda s: told[s["id"]])
    show = rng.choice(sorted({s["show"] for s in new}))
    return rng.choice([s for s in new if s["show"] == show])
