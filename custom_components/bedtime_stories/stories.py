"""What is in a podcast feed, and which story to tell. Nothing in here knows Home Assistant."""

from __future__ import annotations

import random
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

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
    ((12,), re.compile(r"\b(christmas|santa|hanukkah|kwanzaa|elf|elves|reindeer|nutcracker)\b", re.I)),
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
    "for me us to in on is"
)


def topic_words(topic: str) -> set[str]:
    """The words of a request that a story has to have."""
    return words(topic) - _FILLER


def prepare(found: Mapping[str, Iterable[Story]], limits: Mapping[str, tuple[float, float]]) -> Stories:
    """The stories of the shows in `limits` ({show: (shortest, longest)} in minutes), ready to choose from."""
    return {
        show: [
            {
                **story,
                "fits": shortest * 60 <= story["seconds"] <= longest * 60,
                "title_words": words(story["title"]),
                "all_words": words(story["title"] + " " + story["about"]),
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


def choose(
    stories: Stories, topic: str, played: Sequence[str], month: int, rng: random.Random | None = None
) -> Story | None:
    """A story that was not told lately. Every show gets the same chance.

    About a topic: the right length first, else any length, so that the only story about whales is found.
    """
    rng = rng or random.Random()
    # Of a serial only the beginning. Later volumes and parts come by "next".
    everything = [s for show in stories.values() for s in show if s["part"] == 1 and s["volume"] == 1]
    fitting = [s for s in everything if s["fits"]]
    fits: list[Story] = []
    if wanted := topic_words(topic):
        for some in (fitting, everything):
            fits = (
                fits or [s for s in some if wanted <= s["title_words"]] or [s for s in some if wanted <= s["all_words"]]
            )
    else:
        fits = [s for s in fitting if in_season(s["title"], month)]
    if not fits:
        return None
    told = {story_id: index for index, story_id in enumerate(played)}
    new = [s for s in fits if s["id"] not in told]
    if not new:  # all told: the one that is longest ago
        return min(fits, key=lambda s: told[s["id"]])
    show = rng.choice(sorted({s["show"] for s in new}))
    return rng.choice([s for s in new if s["show"] == show])
