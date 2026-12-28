"""Who heard what, and how far. Nothing in here knows Home Assistant."""

from __future__ import annotations

import datetime
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from .stories import Stories, Story, choose, following, matching, named, spoken, topic_words

NOBODY = "nobody"  # a voice that was not recognized
REMEMBER = 3000  # stories that are not repeated: more than there are
OFFER_DAYS, OFFER_TIMES = 30, 3  # offered this long, and not after this many times "a new one"
# Seconds: stopped before the first, it starts again from the beginning; so much is heard twice
BEGUN, BACK = 60, 30

type How = Literal["new", "continue", "next", "after"]


class NoStory(Exception):
    """There is none: for this topic, no next part, nothing to go on with, no feed could be read, no show for them."""

    def __init__(self, why: Literal["topic", "next", "continue", "feeds", "shows"]) -> None:
        """Keep the reason."""
        super().__init__(why)
        self.why = why


@dataclass(frozen=True)
class Offer:
    """What can go on."""

    title: str
    part: int
    unfinished: bool


@dataclass(frozen=True)
class Pick:
    """What to play now."""

    url: str
    title: str
    show: str
    minutes: int  # 0 when it is as long as usual
    seconds: int  # how long it should be, 0 when the feed does not say
    start: int
    token: str  # of this one time, so that a part one child hears does not count for another
    note: dict[str, Any]  # for Book.begin


def _renamed(story_id: str, old: str, new: str) -> str:
    return new + story_id[len(old) :] if story_id.startswith(old + "/") else story_id


def rename(place: dict[str, Any], old: str, new: str) -> None:
    """The show of this place has another name."""
    if place["show"] == old:
        place.update(show=new, id=_renamed(place["id"], old, new))


class Book:
    """The stories, those that were told, and the place of everybody.

    A place is kept for the person, or for the speaker when the voice was not recognized. `where` is the speaker.
    """

    def __init__(self, played: list[str] | None = None, places: dict[str, dict[str, Any]] | None = None) -> None:
        """Start with what was saved."""
        self.stories: Stories = {}
        self.may_hear: Callable[[str, str], bool] = lambda _who, _show: True
        self.played = played or []
        self.places = places or {}

    @staticmethod
    def _keys(who: str, where: str) -> tuple[str, str]:
        """Where the last serial and the last whole story are kept."""
        key = where if who == NOBODY else who
        return key, key + " whole"

    def _newest(self, key: str, where: str) -> dict[str, Any] | None:
        """What is saved here. An unrecognized voice may have gone on with the same story on this speaker since."""
        mine = self.places.get(key)
        here = self.places.get(where + (" whole" if key.endswith(" whole") else ""))
        if mine and here and here.get("by") == NOBODY and here["id"] == mine["id"] and here["at"] > mine["at"]:
            return here
        return mine

    def stories_for(self, who: str) -> Stories:
        """Those of the shows this person may hear."""
        return {show: stories for show, stories in self.stories.items() if self.may_hear(who, show)}

    def _story(self, who: str, place: dict[str, Any]) -> Story | None:
        """What was heard there. None when it is not for this person: another one can have listened on this speaker."""
        if not self.may_hear(who, place["show"]):
            return None
        return next((s for s in self.stories.get(place["show"], []) if s["id"] == place["id"]), None)

    def _pending(
        self, who: str, where: str, asked: bool = False
    ) -> tuple[Story, int | None, str] | tuple[None, None, None]:
        """(story, seconds, key): what can go on and from where; seconds is None for a part that was not begun.

        The one listened to last comes first.
        """
        for key in sorted(self._keys(who, where), key=lambda k: -(self._newest(k, where) or {}).get("at", 0)):
            place = self._newest(key, where)
            if (
                not place
                or time.time() - place["at"] > OFFER_DAYS * 86400
                or (story := self._story(who, place)) is None
            ):
                continue
            if place["heard"]:
                if story := following(story, self.stories):
                    return story, None, key
            # A whole story that was stopped at once was not liked, so only when asked for.
            elif asked or not key.endswith(" whole") or place.get("stopped", 0) >= BEGUN:
                return story, place.get("stopped", 0), key
        return None, None, None

    def offer(self, who: str, where: str) -> Offer | None:
        """What to ask about before telling a new story."""
        story, stopped, key = self._pending(who, where)
        if story is None or self.places[key].get("refused", 0) >= OFFER_TIMES:
            return None
        return Offer(story["title"], story["part"], stopped is not None)

    def choices(self, who: str, where: str, topic: str) -> list[Story]:
        """The stories about a topic to choose from, the best first. Empty when there is nothing to choose."""
        wanted = topic_words(topic)
        story, _, _ = self._pending(who, where)
        if not wanted or (story and wanted <= story["title_words"]):  # goes on with that one
            return []
        found = matching(self.stories_for(who), topic, self.played)
        return found if len(found) > 1 and not named(found[0], topic) else []

    def pick_story(self, story: Story, who: str, where: str) -> Pick:
        """The one that was chosen, from the beginning. It counts only after begin()."""
        return self._pick(story, 0, who, where, tell_length=True)

    def pick(self, who: str, where: str, how: How, topic: str = "") -> Pick:
        """Choose. It counts only after begin().

        new: another one. continue: the rest of the last story, or the next part when that was finished. next: the
        next part of the last serial, also when the last one was not finished. after: the part after the one that was
        offered, or that one when there is none.
        """
        stories = self.stories_for(who)
        if self.stories and not stories:
            raise NoStory("shows")
        if not any(stories.values()):
            raise NoStory("feeds")
        refused = None
        story, stopped, key = self._pending(who, where)
        if how == "continue" and story is None:  # not before: it must be the story that was offered
            story, stopped, key = self._pending(who, where, asked=True)
        elif how == "next":
            serial = self._newest(self._keys(who, where)[0], where)
            last = self._story(who, serial) if serial else None
            if serial and last:
                # Hardly begun, or it did not start: that one is still the next.
                begun = serial["heard"] or serial.get("stopped", 0) >= BEGUN
                if begun and (after := following(last, self.stories)):
                    story, stopped = after, None
                elif not serial["heard"]:
                    story, stopped = last, serial.get("stopped", 0)
        elif how == "after" and story and (stopped or 0) >= BEGUN and (after := following(story, self.stories)):
            story, stopped = after, None
        elif how == "new":
            wanted = topic_words(topic)
            # "A story about the runaway dog", in the middle of that serial, goes on with it.
            if not (story and wanted and wanted <= story["title_words"]):
                if story and not wanted:
                    refused = key
                story, stopped = choose(stories, topic, self.played, datetime.date.today().month), None
        if story is None:
            raise NoStory({"new": "topic", "next": "next"}.get(how, "continue"))
        return self._pick(story, stopped or 0, who, where, tell_length=how == "new", refused=refused)

    def _pick(
        self, story: Story, stopped: int, who: str, where: str, tell_length: bool, refused: str | None = None
    ) -> Pick:
        token = secrets.token_hex(8)
        serial = bool(following(story, self.stories) or story["part"] > 1 or story["volume"] > 1)
        start = stopped - BACK if stopped >= BEGUN else 0
        # What not everybody may hear does not take the place of a voice that is not recognized.
        names = {who, where} if self.may_hear(NOBODY, story["show"]) else {who}
        return Pick(
            url=story["url"],
            title=spoken(story, self.stories),
            show=story["show"],
            minutes=round(story["seconds"] / 60) if tell_length and not story["fits"] and not start else 0,
            seconds=story["seconds"],
            start=start,
            token=token,
            note={
                "names": sorted(names - {NOBODY}),
                "serial": serial,
                "refused": refused,
                "place": {
                    "show": story["show"],
                    "id": story["id"],
                    "heard": False,
                    "stopped": stopped,
                    "token": token,
                    "by": who,
                },
            },
        )

    def begin(self, note: dict[str, Any]) -> None:
        """The story that was picked plays: take it down as told."""
        if refused := self.places.get(note["refused"]):
            refused["refused"] = refused.get("refused", 0) + 1
        for name in note["names"]:
            self.places.pop(name + " whole", None)
            self.places[name if note["serial"] else name + " whole"] = {**note["place"], "at": time.time()}
        told = note["place"]["id"]
        self.played = [*(i for i in self.played if i != told), told][-REMEMBER:]

    def rename(self, old: str, new: str) -> None:
        """A show has another name."""
        self.played = [_renamed(story_id, old, new) for story_id in self.played]
        for place in self.places.values():
            rename(place, old, new)

    def stopped(self, token: str, seconds: float) -> None:
        """That time it was stopped there."""
        self._note(token, stopped=int(seconds))

    def heard(self, token: str) -> None:
        """That time it was played to the end, or nearly."""
        self._note(token, heard=True, stopped=0)

    def _note(self, token: str, **what: Any) -> None:
        for place in self.places.values():
            if place.get("token") == token:
                place.update(what, at=time.time())
