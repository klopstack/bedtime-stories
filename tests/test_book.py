"""Who heard what, and how far."""

import copy
import random
import time

import pytest

from custom_components.bedtime_stories import book as b

from .test_stories import ready, story

BARN = [story("The Barn", part=n) for n in (3, 2, 1)] + [story("The Barn", part=1, volume=2)]


class Listener(b.Book):
    """Short forms. What is picked also plays."""

    def pick(self, *args):
        got = super().pick(*args)
        self.begin(got.note)
        return got

    def listen(self, *args):
        try:
            got = self.pick(*args)
        except b.NoStory as err:
            return err.why
        self.heard(got.token)
        return got.title

    def stop(self, at, *args):
        got = self.pick(*args)
        self.stopped(got.token, at)
        return got.title, got.start


@pytest.fixture
def book():
    out = Listener()
    out.stories = ready(A=BARN, B=[story("Whole", "B")])
    return out


def only(monkeypatch, *them):
    monkeypatch.setattr(b, "choose", lambda *_: ready(*them)["A"][0])


def test_reasons(book):
    with pytest.raises(b.NoStory, match="topic"):
        book.pick("x", "sat", "new", "whales")
    with pytest.raises(b.NoStory, match="next"):
        book.pick("x", "sat", "next")
    with pytest.raises(b.NoStory, match="continue"):
        book.pick("x", "sat", "continue")
    book.stories = {"A": []}
    with pytest.raises(b.NoStory, match="feeds"):
        book.pick("x", "sat", "new")
    assert book.offer("x", "sat") is None


def test_length_is_told_when_unusual(book):
    book.stories = ready(story("Whale", length=3000), story("Fox"))
    assert book.pick("x", "sat", "new", "whale").minutes == 50
    assert book.pick("x", "sat", "new", "fox").minutes == 0


def test_in_order_to_the_end(book):
    assert book.offer("anna", "sat") is None
    told = [book.listen("anna", "sat", "new", "barn")] + [book.listen("anna", "sat", "next") for _ in range(4)]
    assert told == ["The Barn, part 1", "The Barn, part 2", "The Barn, part 3", "The Barn, volume 2, part 1", "next"]
    assert book.offer("anna", "sat") is None


def test_one_child_does_not_hear_for_the_other(book):
    book.pick("anna", "sat", "new", "barn")
    book.listen("tom", "other", "new", "barn")
    assert book.offer("anna", "sat") == b.Offer("The Barn", 1, True)
    assert book.offer("tom", "other").part == 2


def test_only_beginnings_are_new(book):
    assert {book.pick("x", "y", "new").title for _ in range(6)} == {"The Barn, part 1", "Whole"}


def test_each_person_has_an_own_place(book):
    book.listen("anna", "sat", "new", "barn")
    assert book.offer("anna", "elsewhere") == b.Offer("The Barn", 2, False)
    assert book.offer("tom", "sat") is None
    assert book.offer("nobody", "sat").part == 2


def test_goes_on_where_it_stopped(book):
    assert book.stop(400, "anna", "sat", "new", "barn") == ("The Barn, part 1", 0)
    assert book.offer("anna", "other") == b.Offer("The Barn", 1, True)
    assert book.stop(700, "anna", "sat", "continue") == ("The Barn, part 1", 370)
    assert book.stop(20, "anna", "sat", "new", "barn") == ("The Barn, part 1", 670)
    assert book.pick("anna", "sat", "continue").start == 0
    # Nothing was reported, such as after a power cut: the place before stays.
    book.stop(500, "anna", "sat", "continue")
    book.pick("anna", "sat", "continue")
    got = book.pick("anna", "sat", "continue")
    assert got.start == 470
    book.heard(got.token)
    assert (book.offer("anna", "sat").part, book.pick("anna", "sat", "next").start) == (2, 0)


def test_a_whole_story_goes_on_too(book):
    book.stop(300, "anna", "sat", "new", "whole")
    assert book.offer("anna", "sat") == b.Offer("Whole", 1, True)
    got = book.pick("anna", "sat", "continue")
    assert (got.title, got.start) == ("Whole", 270)
    book.heard(got.token)
    assert book.offer("anna", "sat") is None
    assert (book.listen("anna", "sat", "next"), book.listen("anna", "sat", "continue")) == ("next", "continue")
    book.stop(30, "anna", "sat", "new", "whole")
    assert book.offer("anna", "sat") is None
    assert book.pick("anna", "sat", "continue").title == "Whole"


def test_goes_on_with_what_was_offered(book):
    """It asked for one story and played another, which had been stopped after 16 seconds."""
    book.stop(481, "anna", "sat", "new", "barn")
    book.stop(16, "anna", "sat", "new", "whole")
    assert book.offer("anna", "sat").title == "The Barn"
    assert book.stop(700, "anna", "sat", "continue") == ("The Barn, part 1", 451)


def test_offer_and_continue_agree(book):
    rng = random.Random(1)
    asked = 0
    for _ in range(400):
        how = rng.choice(["new", "next", "continue"])
        try:
            got = book.pick("anna", "sat", how, rng.choice(["", "barn", "whole"]) if how == "new" else "")
        except b.NoStory:
            got = None
        if got and rng.random() < 0.9:
            if rng.random() < 0.5:
                book.heard(got.token)
            else:
                book.stopped(got.token, rng.choice([5, 59, 60, 500]))
        if offered := book.offer("anna", "sat"):
            asked += 1
            before = copy.deepcopy(book.places)
            assert book.pick("anna", "sat", "continue").title.startswith(offered.title)
            book.places = before
    assert asked > 50


def test_the_part_after_the_offered_one(book):
    book.stop(700, "anna", "sat", "new", "barn")
    assert book.stop(20, "anna", "sat", "after") == ("The Barn, part 2", 0)
    assert book.stop(700, "anna", "sat", "after") == ("The Barn, part 2", 0)
    book.stop(300, "anna", "sat", "new", "whole")
    assert book.stop(700, "anna", "sat", "after") == ("Whole", 270)  # offered, and it has no more parts


def test_a_sequel_that_came_out_later(book):
    book.listen("anna", "sat", "new", "barn")
    book.listen("anna", "sat", "new", "whole")
    book.stories = ready(A=BARN, B=[story("Whole", "B"), story("Whole", "B", part=2)])
    assert book.offer("anna", "sat") == b.Offer("Whole", 2, False)
    assert book.pick("anna", "sat", "continue").title == "Whole, part 2"


def test_a_voice_that_was_not_recognized(book):
    book.stop(481, "anna", "sat", "new", "barn")
    assert book.stop(621, "nobody", "sat", "continue") == ("The Barn, part 1", 451)
    assert book.pick("anna", "other", "continue").start == 451
    book.stop(481, "anna", "sat", "new", "barn")
    book.stop(621, "nobody", "sat", "continue")
    assert book.pick("anna", "sat", "continue").start == 591
    book.stop(481, "anna", "sat", "continue")
    book.stop(700, "tom", "sat", "new", "barn")  # somebody else, by name
    assert book.pick("anna", "sat", "continue").start == 451
    book.heard(book.pick("nobody", "sat", "continue").token)
    assert book.offer("anna", "sat").part == 2


def test_the_next_part_means_that(book):
    book.stop(700, "anna", "sat", "new", "barn")
    assert book.stop(20, "anna", "sat", "next") == ("The Barn, part 2", 0)
    assert book.stop(700, "anna", "sat", "next") == ("The Barn, part 2", 0)  # hardly begun
    book.stop(300, "anna", "sat", "new", "whole")
    assert book.stop(700, "anna", "sat", "next") == ("The Barn, part 3", 0)
    book.stop(20, "anna", "sat", "next")
    book.stop(300, "anna", "sat", "new", "whole")
    # hardly begun, another in between
    assert book.stop(700, "anna", "sat", "next") == ("The Barn, volume 2, part 1", 0)
    assert book.pick("anna", "sat", "next").start == 670  # the last there is


def test_the_last_one_is_offered(book, monkeypatch):
    book.listen("anna", "sat", "new", "barn")
    book.stop(300, "anna", "sat", "new", "whole")
    assert book.offer("anna", "sat").title == "Whole"
    book.listen("anna", "sat", "continue")
    assert book.offer("anna", "sat") == b.Offer("The Barn", 2, False)
    book.stop(300, "anna", "sat", "new", "whole")
    only(monkeypatch, BARN[2])
    book.listen("anna", "sat", "new")  # "a new one": the old one does not come back
    assert book.offer("anna", "sat").title == "The Barn"


def test_a_whole_story_in_between_keeps_the_place(book):
    book.listen("anna", "sat", "new", "barn")
    book.listen("anna", "sat", "new", "whole")
    assert book.offer("anna", "sat").part == 2


def test_naming_the_serial_goes_on(book):
    book.listen("anna", "sat", "new", "barn")
    assert book.listen("anna", "sat", "new", "the barn") == "The Barn, part 2"


def test_not_offered_for_ever(book, monkeypatch):
    book.listen("anna", "sat", "new", "barn")
    only(monkeypatch, story("Whole", "B"))
    for _ in range(b.OFFER_TIMES):
        assert book.offer("anna", "sat")
        book.pick("anna", "sat", "new")
    assert book.offer("anna", "sat") is None
    assert book.listen("anna", "sat", "next") == "The Barn, part 2"
    later = time.time() + 31 * 86400
    monkeypatch.setattr(time, "time", lambda: later)
    assert book.offer("anna", "sat") is None


def test_only_what_this_person_may_hear(book):
    book.may_hear = lambda who, show: who == "anna" or show == "B"
    assert {book.listen("tom", "sat", "new") for _ in range(20)} == {"Whole"}
    assert book.listen("tom", "sat", "new", "barn") == "topic"
    # Anna's story on this speaker is nothing for a voice that was not recognized.
    book.stop(500, "anna", "sat", "new", "barn")
    assert book.offer("anna", "sat")
    assert book.offer("nobody", "sat") is None
    assert (book.listen("nobody", "sat", "continue"), book.listen("nobody", "sat", "next")) == ("continue", "next")
    assert book.pick("anna", "sat", "continue").start == 470


def test_nothing_for_this_person(book):
    book.may_hear = lambda who, _show: who == "anna"
    assert (book.listen("tom", "sat", "new"), book.listen("tom", "sat", "continue")) == ("shows", "shows")
    book.stories = {"A": []}
    assert (book.listen("anna", "sat", "new"), book.listen("tom", "sat", "new")) == ("feeds", "shows")


def test_a_place_comes_back_when_the_show_is_on_again(book):
    book.stop(500, "anna", "sat", "new", "barn")
    book.may_hear = lambda _who, show: show == "B"
    assert book.offer("anna", "sat") is None
    book.may_hear = lambda *_: True
    assert book.offer("anna", "sat").title == "The Barn"


def test_choices_only_of_shows_for_this_person(book):
    book.stories = ready(
        A=[story("Red Fox"), story("Old Fox")], B=[story("Blue Fox", "B"), story("Fox Den", "B"), story("Hen", "B")]
    )
    book.may_hear = lambda who, show: who == "anna" or show == "B"
    assert {s["title"] for s in book.choices("tom", "sat", "fox")} == {"Blue Fox", "Fox Den"}
    assert len(book.choices("anna", "sat", "fox")) == 4
    book.may_hear = lambda who, show: who == "anna" or show != "B"
    assert {s["title"] for s in book.choices("tom", "sat", "fox")} == {"Red Fox", "Old Fox"}


def test_a_story_not_for_everybody_leaves_the_place_of_the_speaker(book):
    book.stories = ready(A=[story("Dragon")], B=[story("Whole", "B")])
    book.may_hear = lambda who, show: who == "anna" or show == "B"
    book.stop(400, "nobody", "sat", "new", "whole")
    book.stop(500, "anna", "sat", "new", "dragon")
    assert book.pick("nobody", "sat", "continue").start == 370
    assert book.pick("anna", "sat", "continue").title == "Dragon"
