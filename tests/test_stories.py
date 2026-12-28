"""Feeds, and which story to tell."""

import random
from pathlib import Path

import pytest
import yaml

from custom_components.bedtime_stories import stories as s


def item(title, length="15:00", extra="", url="https://x/a.mp3", about="A tale."):
    return (
        f"<item><title>{title}</title><description>{about}</description><guid>{title}</guid>"
        f'<enclosure url="{url}"/><itunes:duration>{length}</itunes:duration>{extra}</item>'
    )


def feed(*items):
    head = '<rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>'
    return (head + "".join(items) + "</channel></rss>").encode()


def story(title, show="A", about="", length=900, part=1, volume=1, last=None):
    return {
        "show": show,
        "title": title,
        "url": f"https://x/{title}/{volume}/{part}.mp3",
        "id": f"{title}/{volume}/{part}",
        "about": about,
        "seconds": length,
        "part": part,
        "volume": volume,
        "last": last or part,
        "series": f"{show}/{title}/{volume}",
    }


def ready(*found, **shows):
    shows = shows or {"A": found}
    return s.prepare(shows, dict.fromkeys(shows, (4, 26)))


@pytest.mark.parametrize(
    ("url", "want"),
    [
        ("https://media.blubrry.com/show/files.example.com/a/b.mp3", "https://files.example.com/a/b.mp3"),
        ("http://media.blubrry.com/show/b.mp3", "http://media.blubrry.com/show/b.mp3"),
        ("https://traffic.megaphone.fm/x.mp3", "https://traffic.megaphone.fm/x.mp3"),
    ],
)
def test_no_detour(url, want):
    assert s.read("A", feed(item("One", url=url)))[0]["url"] == want


def test_only_whole_stories():
    found = ready(
        *s.read(
            "A",
            feed(
                *(item("The Fox"), item("Long One", "1:02:03"), item("Short", "95"), item("Seconds", "900")),
                *(item("No length", ""), item("Season 3 Trailer")),
                item("Extra", extra="<itunes:episodeType>bonus</itunes:episodeType>"),
                item("Ad", extra="<itunes:episodeType>trailer</itunes:episodeType>"),
                item("Rude", extra="<itunes:explicit>true</itunes:explicit>"),
                *(item("Odd", url="file:///etc/passwd"), item("Envy Part 2"), item("birdy-and-gnomes-16")),
                item("Encore: The Fox"),
            ),
        )
    )["A"]
    assert {(x["title"], x["part"]): x["fits"] for x in found} == {
        ("The Fox", 1): True,
        ("Long One", 1): False,
        ("Short", 1): False,
        ("Seconds", 1): True,
        ("No length", 1): False,
        ("Extra", 1): True,
        ("Envy", 2): True,
    }


def choose(them, topic="", played=(), month=6):
    got = s.choose(ready(*them), topic, list(played), month, random.Random(1))
    return got and got["title"]


def test_topic():
    them = [story("The Dragon's Tooth"), story("A Quiet Night", about="Two dragons sleep."), story("The Fox")]
    for asked in ("dragons", "a dragon", "the Dragons please", "dragon’s"):
        assert choose(them, asked) == "The Dragon's Tooth", asked
    assert choose(them, "dragons sleeping") is None
    assert choose(them, "two dragons") == "A Quiet Night"
    assert choose(them, "submarines") is None
    assert choose([story("The Boxer")], "box") is None
    assert choose([story("A Good Part of the Day")]) == "A Good Part of the Day"


def test_any_length_for_a_topic():
    them = [story("The Long Whale", length=5000), story("The Fox"), story("At Sea", about="A whale sings.")]
    assert choose(them, "whales") == "At Sea"
    assert choose(them[:2], "whales") == "The Long Whale"
    assert {choose(them[:2]) for _ in range(5)} == {"The Fox"}
    assert choose(them[:1]) is None


def test_not_again_until_all_were_told():
    them = [story("one"), story("two"), story("three")]
    assert choose(them, played=["two/1/1", "one/1/1"]) == "three"
    assert choose(them, played=["two/1/1", "three/1/1", "one/1/1"]) == "two"


def test_season():
    them = [story("Santa's Sleigh"), story("The Fox")]
    assert {choose(them, month=6) for _ in range(9)} == {"The Fox"}
    assert choose(them, "santa", month=6) == "Santa's Sleigh"
    assert choose(them, played=["The Fox/1/1"], month=12) == "Santa's Sleigh"


@pytest.mark.parametrize(
    ("title", "want"),
    [
        ("Ep. 112: The Brave Hen", "The Brave Hen"),
        ("The Fox (Encore)", "The Fox"),
        ("Encore: The Fox", "The Fox"),
        ("12 Dancing Bears", "12 Dancing Bears"),
        ("The Fox | Folktale", "The Fox"),
        ("✨Encore✨ Puddles 🐖", "Puddles"),
        ("✨Short Story✨ Bernice", "Bernice"),
        ("Encore Stories", "Stories"),
        ("‘The Clever Mouse’", "The Clever Mouse"),
        ("Jack's Hat", "Jack's Hat"),
        ("Encore: 'Stella And The Dragon' | feat. Someone", "Stella And The Dragon"),
        ("Donkey Business - feat. A & B", "Donkey Business"),
        ("The Wind Catcher feat. Lea", "The Wind Catcher"),
        ("Otto the Spider 🕸️", "Otto the Spider"),
        ("Bernice 🐻 | Encore story", "Bernice"),
        ("The Lighthouse: A Wandering Sleep Story", "The Lighthouse"),
        ("Asleep Story", "Asleep Story"),
        ("Bobo: An Adoption Story for Kids", "Bobo"),
        ("1,000 Cranes", "1,000 Cranes"),
        ("The Barn (with a guest)", "The Barn"),
    ],
)
def test_spoken_title(title, want):
    assert s.say(title) == want


@pytest.mark.parametrize(
    ("title", "want"),
    [
        ("The Barn P.26", ("The Barn", 1, 26, 26)),
        ("The Sky: Part Two", ("The Sky", 1, 2, 2)),
        ("Student Vol.2. P.4", ("Student", 2, 4, 4)),
        ("Student V3 - Part 13", ("Student", 3, 13, 13)),
        ("Cat City Ch. 10 & 11", ("Cat City", 1, 10, 11)),
        ("Owl P. 7 - Final", ("Owl", 1, 7, 7)),
        ("Trick Pony P4", ("Trick Pony", 1, 4, 4)),
        ("The Barn", ("The Barn", 1, 1, 1)),
        ("The Party of Chi", ("The Party of Chi", 1, 1, 1)),
        ("Agents 6 and 7", ("Agents 6 and 7", 1, 1, 1)),
        ("Part Two", ("Part Two", 1, 1, 1)),
    ],
)
def test_part_numbers(title, want):
    assert s.parts(title) == want


@pytest.mark.parametrize(
    ("titles", "want"),
    [
        (("Jack’s Hat", "Jack's Hat P.2", "Jacks Hat P.4", "Jack's Hat Vol. 2 P.1"), [(1, 1), (1, 2), (1, 4), (2, 1)]),
        (("The Barn (Part 3)", "The Barn (Part 2)", "The Barn [Part 1]"), [(1, 1), (1, 2), (1, 3)]),
        (("The Barn Part III", "The Barn Part II", "The Barn Part I"), [(1, 1), (1, 2), (1, 3)]),
        (("The Barn", "The Barn P.2", "The Barn Vol.2 P.2", "The Barn Vol.4 P.1"), [(1, 1), (1, 2), (2, 2), (4, 1)]),
    ],
)
def test_order_of_parts(titles, want):
    them = ready(*s.read("A", feed(*(item(t) for t in titles))))
    told, now = [], min(them["A"], key=lambda x: (x["volume"], x["part"]))
    while now:
        told.append((now["volume"], now["part"]))
        now = s.following(now, them)
    assert told == want


def test_a_topic_is_in_the_story_and_not_in_the_credits():
    xml = feed(
        item("True Colors", about="With Ann Bo (Office Space, Blindspot). The hyena gets a coat."),
        item("The Cake", about="A mouse bakes. This story is sponsored by Rocket Shoes."),
        item("Cry Baby Moon", about="It rains."),
        item("The Launch", about="An astronaut goes up."),
        item("Space Mice", about="They squeak."),
    )
    ready = s.prepare({"A": s.read("A", xml)}, {"A": (4, 26)})
    assert next(x["title"] for x in s.matching(ready, "outer space", [])) == "Space Mice"
    assert {x["title"] for x in s.matching(ready, "space", [])} == {"Space Mice", "Cry Baby Moon", "The Launch"}
    # Somebody who wants the moon does not want any rocket.
    assert [x["title"] for x in s.matching(ready, "the moon", [])] == ["Cry Baby Moon"]
    assert s.matching(ready, "", []) == []
    # What was told comes last, however well it fits.
    assert s.matching(ready, "space", ["A/spacemice/1/1"])[-1]["title"] == "Space Mice"
    assert next(x["title"] for x in s.matching(ready, "cry baby moon", ["A/crybabymoon/1/1"])) == "Cry Baby Moon"


def test_an_actor_who_stars_is_no_star():
    xml = feed(
        item("Something Fishy", about="Jon Doe stars in this tale, with an all-star cast."),
        item("The Sky", about="Two stars talk."),
    )
    ready = s.prepare({"A": s.read("A", xml)}, {"A": (4, 26)})
    assert [x["title"] for x in s.matching(ready, "stars", [])] == ["The Sky"]


def test_a_named_story_of_another_length():
    xml = feed(item("Cat City", length="50:00"), item("The Cat of the City", length="10:00"))
    ready = s.prepare({"A": s.read("A", xml)}, {"A": (4, 26)})
    assert [x["title"] for x in s.matching(ready, "cat city", [])] == ["Cat City", "The Cat of the City"]
    assert [x["title"] for x in s.matching(ready, "cats", [])] == ["The Cat of the City"]
    # Also when it was told.
    assert s.matching(ready, "cat city", ["A/catcity/1/1"])[0]["title"] == "Cat City"


def test_the_feed_of_story_narrator():
    """Made by https://github.com/klopstack/story-narrator."""
    (found,) = s.read("Our Own Stories", (Path(__file__).parent / "feeds/story-narrator.xml").read_bytes())
    assert found["title"] == "The Story of Miss Moppet"
    assert found["url"] == "http://nas.local/stories/the-story-of-miss-moppet.mp3"
    assert found["seconds"] == 126
    assert "Beatrix Potter" in found["about"]


@pytest.mark.parametrize(
    ("topic", "title"),
    [
        ("wolves", "The Wolf"),
        ("a wolf", "Three Wolves"),
        ("mice", "The Mouse"),
        ("soccer", "The Football"),
        ("a spaceship", "The Rocket"),
        ("space", "The Spaceship"),
        ("farm animals", "The Cow"),
        ("birds", "The Owl"),
        ("cookies", "Two Cookies"),
        ("baking", "Two Cookies"),
        ("something scary", "The Zombies"),
        ("winter", "A Snowman"),
        ("grandma", "The Grandmother"),
    ],
)
def test_related_topics(topic, title):
    ready = s.prepare({"A": s.read("A", feed(item(title), item("Something Else")))}, {"A": (4, 26)})
    assert [x["title"] for x in s.matching(ready, topic, [])] == [title]


@pytest.mark.parametrize(
    ("topic", "title"),
    [
        ("a rocket", "The Moon"),  # only the other way round
        ("an owl", "The Bird"),
        ("a cow", "The Farm"),
        ("autumn", "Ann Falls Off Her Bike"),
        ("fire", "The Truck"),
        ("baking", "Cookie Is At The Vet"),
        ("rain", "Puddles the Skunk"),
    ],
)
def test_not_related(topic, title):
    ready = s.prepare({"A": s.read("A", feed(item(title)))}, {"A": (4, 26)})
    assert s.matching(ready, topic, []) == []


def test_related_only_in_its_season():
    xml = feed(item("The Halloween Party"), item("The Santa Puppy"))
    ready = s.prepare({"A": s.read("A", xml)}, {"A": (4, 26)})

    def titles(topic, month):
        return {x["title"] for x in s.matching(ready, topic, [], month=month)}

    assert titles("something scary", 4) == set()
    assert titles("something scary", 10) == {"The Halloween Party"}
    # Asked for by name it is there all year.
    assert titles("halloween", 4) == {"The Halloween Party"}
    assert titles("christmas", 6) == titles("xmas", 6) == {"The Santa Puppy"}


def test_related_only_in_its_season_by_description():
    xml = feed(
        item("The Old Oak", about="A spooky tale for halloween."),
        item("The Cart", about="A heartwarming christmas story."),
    )
    ready = s.prepare({"A": s.read("A", xml)}, {"A": (4, 26)})

    def titles(topic, month):
        return {x["title"] for x in s.matching(ready, topic, [], month=month)}

    assert titles("something scary", 6) == titles("holiday", 6) == set()
    assert titles("something scary", 10) == titles("holiday", 10) == {"The Old Oak"}
    assert titles("holiday", 12) == titles("xmas", 6) == {"The Cart"}


def test_whom_to_share_it_with_is_not_what_it_is_about():
    xml = feed(item("The Iron", about="A shirt is creased. Please share it with all worms who despise ironing."))
    ready = s.prepare({"A": s.read("A", xml)}, {"A": (4, 26)})
    assert s.matching(ready, "worms", []) == []


def test_topics_yaml():
    """Some mistakes would only lose words, without any error, and others keep the integration from loading."""
    text = Path(s.__file__).with_name("topics.yaml").read_text(encoding="utf-8")
    topics = yaml.safe_load(text)
    assert set(topics) == {"same", "related"}
    assert all(isinstance(group, list) for group in [*topics["same"], *topics["related"].values()])  # the brackets
    assert all(isinstance(topic, str) for topic in topics["related"])  # not off, no and the like
    assert all(isinstance(word, str) for group in [*topics["same"], *topics["related"].values()] for word in group)
    same = [word for group in topics["same"] for word in s.words(" ".join(group))]
    assert len(same) == len(set(same))
    # Of a key that is there twice, YAML keeps only the last.
    keys = [key.value for key, _ in yaml.compose(text).value[1][1].value]
    assert all(len(s.words(key)) == 1 for key in keys)
    related = [next(iter(s.words(key))) for key in keys]
    assert len(related) == len(set(related))
