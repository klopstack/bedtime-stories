"""Watch one story on one speaker: keep the place, and tell when it is over."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Literal

from homeassistant.components.media_player import (
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_DURATION,
    ATTR_MEDIA_POSITION,
    ATTR_MEDIA_POSITION_UPDATED_AT,
    ATTR_MEDIA_REPEAT,
    ATTR_MEDIA_TITLE,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.const import ATTR_SUPPORTED_FEATURES, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

LAST_MINUTE = 60  # thanks and names: from here on it counts as heard
END = 1.5  # stop this many seconds before the end, or the player's autoplay starts something
NEARLY = 5  # something else that starts with so little left is autoplay, not a person
GAP = 15  # seconds of silence that can be between the end and autoplay
LATE = 600  # seconds in which a story that was asked for can still start, or go on where nobody can tell what plays
MISSED = 600  # so long after the end, when Home Assistant was restarted meanwhile, it can still be autoplay
FRESH = 15  # seconds: a story that is further was already playing before
SAVE_EVERY = 120  # seconds, for a power cut
GIVE_UP = 13 * 3600  # it did not play for so long
SOON = 30  # seconds in which something new on a player that does not tell the address is this story

# What the speaker needs when a story is over: nothing, the story out of its queue, or to stop as well.
type After = Literal["nothing", "clear", "stop"]


def _now() -> float:
    return dt_util.utcnow().timestamp()


def _known(state: State | None) -> bool:
    return state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)


class Session:
    """One story, from the moment it is asked for until it is over or another one takes its place.

    It does nothing to the speaker. What a person plays in between is left alone, and the story can go on after it.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        player: str,
        token: str,
        url: str,
        on_start: Callable[[Session], None],
        on_change: Callable[[Session], None],
        on_end: Callable[[Session, After], None],
        is_guarded: Callable[[str], bool],
        is_next: Callable[[Session, State], bool],
        note: dict[str, Any],
        *,
        start: int = 0,
        expected: float = 0,
        loading: bool = True,
        title: str | None = None,
        position: float = 0,
        at: float | None = None,
        duration: float = 0,
        heard: bool = False,
        known: float | None = None,
        lost: bool = False,
    ) -> None:
        """Take the values of as_dict() after a restart.

        on_start: it plays, and has to go to second `start`. on_change: the place has to be saved. on_end: it is over.
        is_guarded: the player will not play anything by itself after the story, so nothing has to be guessed.
        is_next: that is the story that was asked for after this one. note: what the book has to know when it plays.
        """
        self.hass = hass
        self.player, self.token, self.url = player, token, url
        self.start_at, self.expected = start, expected  # expected: the length in the feed
        self.loading = loading  # it did not play yet
        # Only for a player that does not tell the address of what it plays; "" when it tells no title either.
        self.title = title
        self.position, self.at, self.duration, self.heard = position, at, duration, heard
        # The last place that is certain, while the speaker is not there. It may have gone on, or not.
        self._known = known
        self._restored = known is not None
        self._lost = lost  # the speaker went away while Home Assistant was running
        self._on_start, self._on_change, self._on_end = on_start, on_change, on_end
        self._is_guarded, self._is_next = is_guarded, is_next
        self.note = note
        self.aside = False  # something else plays, and the story can go on after it
        self._before = hass.states.get(player)
        self._told_at: float = 0  # when the player accepted it
        self._paused_at: float = 0
        self._stale: tuple[Any, Any] | None = None  # a position from before a pause, that the player still gives
        self._resumed: float = 0
        self._over: float | None = None  # when it was played to the end
        self._silent_since: float | None = None
        self.accepted = False
        self._ended = False
        self.settled = asyncio.Event()  # it plays, or it is not wanted any more
        self._timer: CALLBACK_TYPE | None = None
        self._untrack: CALLBACK_TYPE | None = None

    def as_dict(self) -> dict[str, Any]:
        """What is needed to go on after a restart."""
        keys = ("player", "token", "url", "expected", "loading", "title", "position", "at", "duration", "heard")
        return {
            **{key: getattr(self, key) for key in keys},
            "start": self.start_at,
            "known": self.place,
            "lost": self._lost,
            "note": self.note,
        }

    @property
    def place(self) -> float:
        """How far it is now, in seconds. `at` is when `position` was right, None when it does not play."""
        if self._known is not None:
            return self._known
        place = self.position + (max(0, _now() - self.at) if self.at is not None else 0)
        return min(place, self.duration) if self.duration else place

    @property
    def left(self) -> float | None:
        """Seconds to the end, less than 0 when it should be over; None when the length is not known."""
        if not self.duration:
            return None
        return self.duration - self.position - (_now() - self.at if self.at is not None else 0)

    @callback
    def watch(self, accepted: bool = False) -> None:
        """Begin. `accepted`: the player was just told to play it, and agreed."""
        if self._ended:
            return
        if accepted:
            self._told_at = _now()
            self.accepted = True
        self._untrack = async_track_state_change_event(self.hass, self.player, self._changed)
        self._look(self.hass.states.get(self.player))

    @callback
    def close(self) -> None:
        """Do not watch any more, and leave the speaker alone."""
        self._ended = True
        self.settled.set()
        self._cancel_timer()
        if self._untrack:
            self._untrack()
            self._untrack = None

    def plays_something_else(self) -> bool:
        """Whether something plays that did not play when the story was asked for."""
        state = self.hass.states.get(self.player)
        return state is not None and state.state == MediaPlayerState.PLAYING and self._is_new(state)

    @callback
    def _end(self, after: After) -> None:
        self.close()
        self._on_end(self, after)

    def _guarded(self, state: State) -> bool:
        return self._is_guarded(self.player) and state.attributes.get(ATTR_MEDIA_REPEAT, "off") == "off"

    @callback
    def _cancel_timer(self) -> None:
        if self._timer:
            self._timer()
            self._timer = None

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        self._look(event.data["new_state"])

    @callback
    def _tick(self, _now: Any) -> None:
        self._timer = None
        self._look(self.hass.states.get(self.player))
        if not self._ended:
            self._on_change(self)

    def _is_new(self, state: State) -> bool:
        keys = (ATTR_MEDIA_CONTENT_ID, ATTR_MEDIA_TITLE)
        now = tuple(state.attributes.get(key) for key in keys)
        before = self._before
        return any(now) and (
            before is None
            or before.state != MediaPlayerState.PLAYING
            or now != tuple(before.attributes.get(key) for key in keys)
        )

    def _is_this(self, state: State) -> bool:
        """Whether the speaker has this story, playing or not."""
        content, title = state.attributes.get(ATTR_MEDIA_CONTENT_ID), state.attributes.get(ATTR_MEDIA_TITLE)
        if content:
            return self.url in str(content)
        return self.title is not None and (title or "") == self.title

    def _starts(self, state: State) -> bool:
        """Whether the story that was asked for plays now."""
        if state.attributes.get(ATTR_MEDIA_CONTENT_ID):
            if not self._is_this(state):
                return False
            if (
                self._before is None
                or self._before.state != MediaPlayerState.PLAYING
                or not self._is_this(self._before)
            ):
                return True
            # The same one was playing already. It begins again at 0, and until then it is still the old one.
            position = float(state.attributes.get(ATTR_MEDIA_POSITION) or 0)
            measured = state.attributes.get(ATTR_MEDIA_POSITION_UPDATED_AT)
            return position + (max(0, _now() - measured.timestamp()) if measured else 0) < FRESH
        if not state.attributes.get(ATTR_MEDIA_TITLE):  # it tells nothing, so its word has to do
            return self.accepted and _now() - self._told_at < SOON
        # A player that does not tell the address: something else than before, just after it was told to play this.
        return _now() - self._told_at < SOON and self._is_new(state)

    def _learn(self, state: State) -> None:
        """Some players say a moment later what they play."""
        if content := state.attributes.get(ATTR_MEDIA_CONTENT_ID):
            if self.url in str(content):
                self.title = None
        elif (title := state.attributes.get(ATTR_MEDIA_TITLE)) and _now() - self._told_at < SOON:
            self.title = title

    def may_be(self, state: State) -> bool:
        """Whether this is the story that was asked for, and not autoplay after the one before."""
        return self.loading and self._starts(state)

    @callback
    def _look(self, state: State | None) -> None:
        """Take in what the speaker does now."""
        if self._ended:
            return
        self._cancel_timer()
        if self.loading:
            if state is not None and state.state == MediaPlayerState.PLAYING and self._starts(state):
                self.loading = False
                if not state.attributes.get(ATTR_MEDIA_CONTENT_ID):
                    self.title = state.attributes.get(ATTR_MEDIA_TITLE) or ""
                self._take(state)
                if self.start_at and state.attributes.get(ATTR_MEDIA_POSITION) is not None:
                    self._known = self.start_at  # until the player got there
                elif self.start_at and state.attributes.get(ATTR_SUPPORTED_FEATURES, 0) & MediaPlayerEntityFeature.SEEK:
                    self.position = self.start_at  # it never says where it is
                self._schedule()
                self.settled.set()
                self._on_start(self)  # last: it changes the speaker, and that comes in here again
            else:
                self._wait()
            return
        if self.title == "" and state is not None and state.state == MediaPlayerState.PLAYING:
            self._learn(state)
        if not _known(state):
            if self._known is None:
                self._known = self.place
                self._lost = True
                self._on_change(self)
            self._wait()
        elif state.state == MediaPlayerState.PLAYING and self._is_this(state):
            self._take(state)
            left, returned, self.aside = self.left, self.aside, False
            if left is not None and left <= END:
                self._note_heard()
                if not self._guarded(state):
                    self._end("stop")
                    return
            self._schedule()
            if returned:
                self._on_change(self)
        elif (
            state.state == MediaPlayerState.PLAYING
            and not self._guarded(state)
            and self._is_autoplay()
            and not self._is_next(self, state)
        ):
            self._note_heard()
            self._end("stop")
        else:
            self._pause(state)
            self._wait()
            if state.state == MediaPlayerState.PLAYING and not self.aside:
                self.aside = True
                self._on_change(self)

    def _is_autoplay(self) -> bool:
        """Something else plays. Did the player start it by itself, because the story was over?"""
        if self._over is not None:
            return _now() - self._over < GAP
        left = self.left
        if self.at is None or left is None:
            return False
        if self._known is None:
            return left < NEARLY
        # At the first look after a restart of Home Assistant. A speaker that was away had perhaps no power: then what
        # plays was started by a person.
        return self._restored and not self._lost and -MISSED < left < NEARLY

    @callback
    def _schedule(self) -> None:
        """Look again when something is due."""
        wait: float = SAVE_EVERY
        if (left := self.left) is not None:
            if left <= LAST_MINUTE:
                self._note_heard()
            if left > END:  # else it takes longer than the player said
                wait = min(wait, left - LAST_MINUTE if left > LAST_MINUTE else left - END + 0.2)
        self._timer = async_call_later(self.hass, max(0.2, wait), self._tick)

    @callback
    def _wait(self) -> None:
        """It does not play. "Resume" goes on with it, until it is given up."""
        now = _now()
        if self._silent_since is None:
            self._silent_since = now
        wait = GAP if self._over is not None else LATE if self.loading or self.title == "" else GIVE_UP
        self._timer = async_call_later(self.hass, max(0.2, self._silent_since + wait - now), self._give_up)

    @callback
    def _give_up(self, _now: Any) -> None:
        self._timer = None
        state = self.hass.states.get(self.player)
        # Not left in the queue: "resume" would play it without anybody who watches.
        self._end("clear" if state and _known(state) and state.state != MediaPlayerState.PLAYING else "nothing")

    @callback
    def _take(self, state: State) -> None:
        """Position and length, from a speaker that plays."""
        now = _now()
        self._known = self._silent_since = self._over = None
        self._lost = False
        if self.at is None:
            self._resumed = now
        attributes = state.attributes
        self.duration = float(attributes.get(ATTR_MEDIA_DURATION) or self.duration)
        if (position := attributes.get(ATTR_MEDIA_POSITION)) is None:
            self.at = now if self.at is None else self.at
            return
        measured = attributes.get(ATTR_MEDIA_POSITION_UPDATED_AT)
        if self.at is None and measured and measured.timestamp() < self._paused_at:
            self._stale = (position, measured)
            self.at = now
        if self._stale == (position, measured):
            return  # our own place is better
        self._stale = None
        self.position = float(position)
        # A position from before the pause does not count the pause.
        self.at = max(measured.timestamp() if measured else state.last_updated_timestamp, self._resumed)

    @callback
    def _pause(self, state: State) -> None:
        """It does not play now: the place stays."""
        if self.at is None:
            return
        # While it is still on the way to its place, that says nothing about the player's own position.
        self._paused_at = 0 if self._known is not None else _now()
        # After the speaker was gone nobody knows whether it went on, so not then.
        if self._known is None:
            if self.left is not None:
                # A stream can be shorter than the player said. Without autoplay it is simply quiet then.
                if self.left < (LAST_MINUTE if self._guarded(state) else NEARLY):
                    self._over = None if state.state == MediaPlayerState.PAUSED else self._paused_at
                    self._note_heard()
            elif 0 < self.expected - LAST_MINUTE < self.place:
                self._note_heard()
        self.position, self.at, self._known = self.place, None, None
        self._on_change(self)

    @callback
    def _note_heard(self) -> None:
        if not self.heard:
            self.heard = True
            self._on_change(self)
