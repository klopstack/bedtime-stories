"""Tell stories: read the feeds, talk, play."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from enum import IntFlag
from typing import Any

from homeassistant.components.assist_satellite import DOMAIN as SATELLITE_DOMAIN
from homeassistant.components.assist_satellite import AssistSatelliteEntityFeature
from homeassistant.components.conversation import ConversationInput
from homeassistant.components.conversation.agent_manager import get_agent_manager
from homeassistant.components.media_player import (
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_ENQUEUE,
    ATTR_MEDIA_SEEK_POSITION,
    MediaPlayerEnqueue,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.components.media_player import DOMAIN as PLAYER_DOMAIN
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_HOMEASSISTANT_STOP,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import CALLBACK_TYPE, Context, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .answers import understand, understand_choice
from .book import NOBODY, Book, How, NoStory, Offer, Pick, rename
from .const import (
    CONF_AGE,
    CONF_ALSO,
    CONF_FEED,
    CONF_LONGEST,
    CONF_NEVER,
    CONF_OTHERS_AGE,
    CONF_PERSON,
    CONF_RATING,
    CONF_SHORTEST,
    DEFAULT_LONGEST,
    DEFAULT_SHORTEST,
    DOMAIN,
    SUBENTRY_LISTENER,
    SUBENTRY_SHOW,
)
from .listeners import Listener
from .sentences import SENTENCES
from .session import After, Session
from .speakers import async_autoplay, async_player, async_satellite, async_who
from .stories import PARSER, Story, prepare, read

_LOGGER = logging.getLogger(__name__)

MAX_FEED = 40_000_000
FEED_TIMEOUT = 25  # seconds
REFRESH = timedelta(days=1)
START_TIMEOUT = 30  # seconds until a story has to play
SILENCE_TRIES = 20  # one second apart
ASIDE = 60  # seconds that something else plays until autoplay is there for it
CHOICES = 3  # stories in one question: more are hard to remember
QUESTIONS = 4  # at most, until one is chosen
RETRY = 60  # seconds until a switch that is not available is tried again
ONE_MOMENT = "One moment."

type BedtimeStoriesConfigEntry = ConfigEntry[Storyteller]


class FeedError(Exception):
    """This feed gives no stories."""


async def async_fetch(hass: HomeAssistant, show: str, feed: str) -> list[Story]:
    """Read the stories of one show."""
    try:
        async with asyncio.timeout(FEED_TIMEOUT):
            async with async_get_clientsession(hass).get(
                feed, headers={"User-Agent": "podcast-client/1.0"}, raise_for_status=True
            ) as answer:
                body = bytearray()
                async for chunk in answer.content.iter_chunked(65536):
                    body += chunk
                    if len(body) > MAX_FEED:
                        raise FeedError("too large")
        stories = await hass.async_add_executor_job(read, show, bytes(body))
    except FeedError:
        raise
    except Exception as err:  # whatever is wrong with it, the other shows go on
        raise FeedError(f"{type(err).__name__} {err}") from err
    if not stories:
        raise FeedError("no stories in it")
    return stories


async def async_wait_state(
    hass: HomeAssistant, entity_id: str, wanted: Callable[[State], bool], within: float
) -> State | None:
    """The state of this entity as soon as it is as wanted, None when that takes too long."""
    found: asyncio.Future[State] = hass.loop.create_future()

    @callback
    def look(state: State | None) -> None:
        if state is not None and not found.done() and wanted(state):
            found.set_result(state)

    @callback
    def changed(event: Event[EventStateChangedData]) -> None:
        look(event.data["new_state"])

    untrack = async_track_state_change_event(hass, entity_id, changed)
    look(hass.states.get(entity_id))
    try:
        async with asyncio.timeout(within):
            return await found
    except TimeoutError:
        return None
    finally:
        untrack()


class Storyteller:
    """Everything of the one configuration entry."""

    def __init__(self, hass: HomeAssistant, entry: BedtimeStoriesConfigEntry) -> None:
        """Nothing is read yet."""
        self.hass = hass
        self.entry = entry
        self.book = Book()
        # For each player at most one that began, and one that was asked for after it
        self.sessions: list[Session] = []
        self._latest: dict[str, str] = {}  # what was asked for last on each player
        self._locks: dict[str, asyncio.Lock] = {}
        self._autoplay: set[str] = set()  # the players where it was switched off for a story
        self._timers: dict[str, CALLBACK_TYPE] = {}
        self._stopping = False
        self._found: dict[str, list[Story]] = {}
        self._feeds: dict[str, str] = {}  # the address each of these came from
        self._read_at: float = 0
        self._store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN)
        self._story_store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.stories")
        self._refreshing: asyncio.Task[dict[str, int]] | None = None

    # Beginning and end

    @property
    def shows(self) -> dict[str, dict[str, Any]]:
        """The shows by name."""
        return {entry.title: dict(entry.data) for entry in self.entry.get_subentries_of_type(SUBENTRY_SHOW)}

    def _who_may_hear(self) -> Callable[[str, str], bool]:
        """Read the settings once: a change of them loads the entry again."""
        ratings = {name: show.get(CONF_RATING, 0) for name, show in self.shows.items()}
        names = {show.subentry_id: show.title for show in self.entry.get_subentries_of_type(SUBENTRY_SHOW)}
        listeners = {
            listener.data[CONF_PERSON]: Listener(
                listener.data[CONF_AGE],
                *({names[i] for i in listener.data.get(key, ()) if i in names} for key in (CONF_ALSO, CONF_NEVER)),
            )
            for listener in self.entry.get_subentries_of_type(SUBENTRY_LISTENER)
        }
        others = Listener(self.entry.options.get(CONF_OTHERS_AGE, 0))
        return lambda who, show: listeners.get(who, others).may_hear(show, ratings.get(show, 0))

    async def async_start(self) -> None:
        """Take up what was saved, and listen."""
        saved = await self._store.async_load() or {}
        self.book = Book(saved.get("played"), saved.get("places"))
        self.book.may_hear = self._who_may_hear()
        shows = self.shows
        renamed = False
        listed = await self._story_store.async_load() or {}
        if listed.get("parser") == PARSER:
            self._feeds, self._read_at = listed["feeds"], listed["at"]
            # With another name it is the same show. With another address its stories are not wanted any more.
            names = {show[CONF_FEED]: name for name, show in shows.items()}
            for old, feed in self._feeds.items():
                if (name := names.get(feed)) and name != old:
                    self.book.rename(old, name)
                    for data in saved.get("sessions", []):
                        if data["loading"]:
                            rename(data["note"]["place"], old, name)
                    renamed = True
                    self._read_at = 0  # the name is in every story
                elif name:
                    self._found[name] = listed["shows"][name]
        await self._async_prepare()

        self._autoplay = set(saved.get("autoplay", []))
        for player in self._autoplay:
            self._settle_autoplay(player, RETRY)
        for data in saved.get("sessions", []):
            self._new_session(**data).watch()

        if renamed:
            self._save()

        manager = get_agent_manager(self.hass)
        for how, sentences in SENTENCES.items():
            self.entry.async_on_unload(manager.register_trigger(sentences, self._sentence(how)))
        self.entry.async_on_unload(async_track_time_interval(self.hass, self._async_daily, REFRESH))
        self.entry.async_on_unload(self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._async_stopping))
        if set(shows) - set(self._found) or dt_util.utcnow().timestamp() - self._read_at > REFRESH.total_seconds():
            self.entry.async_create_background_task(self.hass, self.async_refresh(), f"{DOMAIN} feeds")

    async def async_stop(self) -> None:
        """Save, and leave the speakers alone. The watching goes on at the next start."""
        self._stopping = True
        for timer in self._timers.values():
            timer()
        self._timers.clear()
        self._save_places()
        for session in self.sessions:
            # From here on the players go away, and that says nothing about the speakers.
            session.close()
        await self._store.async_save(self._data())

    async def _async_stopping(self, _event: Event) -> None:
        await self.async_stop()

    def _data(self) -> dict[str, Any]:
        return {
            "played": self.book.played,
            "places": self.book.places,
            "sessions": [session.as_dict() for session in self.sessions],
            "autoplay": sorted(self._autoplay),
        }

    @callback
    def _save(self) -> None:
        if self._stopping:
            return
        self._store.async_delay_save(self._data, 1)

    # Feeds

    async def _async_prepare(self) -> None:
        options = self.entry.options
        limits = {
            name: (
                show.get(CONF_SHORTEST, options.get(CONF_SHORTEST, DEFAULT_SHORTEST)),
                show.get(CONF_LONGEST, options.get(CONF_LONGEST, DEFAULT_LONGEST)),
            )
            for name, show in self.shows.items()
        }
        self.book.stories = await self.hass.async_add_executor_job(prepare, self._found, limits)

    async def _async_daily(self, _now: datetime) -> None:
        await self.async_refresh()

    async def async_refresh(self) -> dict[str, int]:
        """Read the feeds again. Returns how many stories each show has."""
        if self._refreshing is None or self._refreshing.done():
            self._refreshing = self.entry.async_create_background_task(
                self.hass, self._async_refresh(), f"{DOMAIN} refresh"
            )
        return await asyncio.shield(self._refreshing)

    async def _async_refresh(self) -> dict[str, int]:
        shows = self.shows

        async def fetch(name: str) -> list[Story]:
            try:
                return await async_fetch(self.hass, name, shows[name][CONF_FEED])
            except FeedError as err:
                _LOGGER.warning("%s could not be read, the stories from before stay: %s", name, err)
                return self._found.get(name, []) if self._feeds.get(name) == shows[name][CONF_FEED] else []

        found = await asyncio.gather(*(fetch(name) for name in shows))
        self._found = dict(zip(shows, found, strict=True))
        self._feeds = {name: show[CONF_FEED] for name, show in shows.items()}
        if any(self._found.values()):
            self._read_at = dt_util.utcnow().timestamp()
        await self._async_prepare()
        await self._story_store.async_save(
            {"parser": PARSER, "at": self._read_at, "feeds": self._feeds, "shows": self._found}
        )
        return {name: len(stories) for name, stories in self._found.items()}

    # Talking

    def _sentence(self, how: How | None) -> Callable[..., Any]:
        async def heard(user_input: ConversationInput, result: Any) -> str:
            topic = result.entities.get("topic")
            satellite = async_satellite(self.hass, user_input.satellite_id, user_input.device_id)
            who = await async_who(self.hass, user_input.context)
            return await self.async_tell(satellite, who, how, topic.text if topic else "", user_input.context)

        return heard

    async def async_tell(
        self,
        satellite: str | None,
        who: str,
        how: How | None,
        topic: str = "",
        context: Context | None = None,
        *,
        asking: str = "",
        speak: bool = False,
    ) -> str:
        """Find a story and start it as soon as the speaker is quiet. Returns what to say now.

        Without `how` it asks first when there is a story that can go on, and with a topic it asks which of some
        stories. It then says `asking`. With `speak` it says
        everything itself: for an automation, because then nobody talked to the speaker.
        """
        player = async_player(self.hass, satellite) if satellite else None
        if satellite is None or player is None:
            return "I don't know which speaker to use."
        self._save_places()
        topic = topic.strip().removesuffix(" please").strip(" .,!?")
        can_ask = self._can(self.hass.states.get(satellite), AssistSatelliteEntityFeature.START_CONVERSATION)
        if how is None and not topic and can_ask and (offer := self.book.offer(who, satellite)):
            self._background(self._async_ask(satellite, who, offer, context))
            return asking
        mine = self.book.stories_for(who)
        # Reading them again does not help somebody for whom there is no show.
        if not any(mine.values()) and (mine or not self.book.stories):
            await self.async_refresh()
        may_choose = how in (None, "new") and can_ask and not speak
        if may_choose and (choices := self.book.choices(who, satellite, topic)):
            self._background(self._async_choose(satellite, who, topic, choices, context))
            return asking
        message, pick = await self._async_pick(satellite, player, who, how or "new", topic)
        if speak or pick:
            self._background(self._async_say_and_play(satellite, message if speak else "", player, pick, context))
        return message

    async def _async_pick(
        self, satellite: str, player: str, who: str, how: How, topic: str = ""
    ) -> tuple[str, Pick | None]:
        try:
            pick = self.book.pick(who, satellite, how, topic)
        except NoStory as err:
            if err.why == "shows":
                if who == NOBODY:
                    return "I can't tell who is talking, and I don't have stories for everybody.", None
                return "I don't have stories for you yet.", None
            if err.why == "topic" and topic:
                return f"I don't have a story about {topic}. Say, tell me a story, for a different one.", None
            if err.why == "next":
                return "There is no next part. Say, tell me a story, for a different one.", None
            if err.why == "continue":
                return "There is no story to go on with. Say, tell me a story.", None
            return "Sorry, I can't get to the stories right now.", None
        return self._message(player, pick), pick

    def _message(self, player: str, pick: Pick) -> str:
        # Some players only know once they play whether they can go to a place. Nothing is promised then.
        there = pick.start and self._can(self.hass.states.get(player), MediaPlayerEntityFeature.SEEK)
        source = "where you left off" if there else pick.show
        length = f" It takes {pick.minutes} minutes." if pick.minutes else ""
        return f"Playing {pick.title}, from {source}.{length}"

    async def _async_ask(self, satellite: str, who: str, offer: Offer, context: Context | None) -> None:
        """A new story, or on with the last one?"""
        # Let the conversation that started this finish first.
        await self._async_quiet(satellite, 10)
        rest = "keep going with" if offer.unfinished else "hear the next part of"
        said = await self._async_question(
            satellite, f"Do you want a new story, or do you want to {rest} {offer.title}?", context
        )
        if not said:
            return
        choice = understand(said, offer.title, offer.unfinished)
        player = async_player(self.hass, satellite)
        _LOGGER.debug("Understood the answer as: %s", choice)
        pick = None
        if choice == "none":
            message = "Okay."
        elif choice == "unclear":
            other = "keep going with the story." if offer.unfinished else "the next part."
            message = f"Sorry, I did not understand. Say, tell me a new story, or, {other}"
        elif player is None:
            message = "I don't know which speaker to use."
        else:
            message, pick = await self._async_pick(satellite, player, who, choice)
        await self._async_say_and_play(satellite, message, player, pick, context)

    async def _async_question(self, satellite: str, question: str, context: Context | None) -> str:
        """What somebody answers, "" when nobody does."""
        try:
            async with asyncio.timeout(90):
                answer = await self.hass.services.async_call(
                    SATELLITE_DOMAIN,
                    "ask_question",
                    {ATTR_ENTITY_ID: satellite, "question": question, "preannounce": False},
                    blocking=True,
                    context=context,
                    return_response=True,
                )
        except Exception as err:  # nobody answered is an error too, and there is nothing more to say
            _LOGGER.debug("No answer on %s: %s", satellite, err)
            return ""
        return str((answer or {}).get("sentence") or "").strip()

    async def _async_choose(
        self, satellite: str, who: str, topic: str, choices: list[Story], context: Context | None
    ) -> None:
        """Which of these stories?"""
        await self._async_quiet(satellite, 10)
        now, later = choices[:CHOICES], choices[CHOICES:]
        numbers = ("One", "Two", "Three")
        intro = f"I have stories about {topic}."
        message, pick = "", None
        for _ in range(QUESTIONS):
            names = [f"{number}: {story['title']}" for number, story in zip(numbers, now, strict=False)]
            listed = f"{'. '.join(names[:-1])}. Or {names[-1][0].lower()}{names[-1][1:]}" if names[1:] else names[0]
            said = await self._async_question(
                satellite, f"{intro} {listed}. {'Which one?' if names[1:] else 'Do you want that one?'}", context
            )
            if not said:
                return
            choice = understand_choice(said, [story["title"] for story in now])
            _LOGGER.debug("Understood the answer as: %s", choice)
            if isinstance(choice, int):
                if player := async_player(self.hass, satellite):
                    pick = self.book.pick_story(now[choice], who, satellite)
                    message = self._message(player, pick)
                else:
                    message = "I don't know which speaker to use."
                break
            if choice == "none":
                message = "Okay."
                break
            if choice == "other":
                if not later:
                    message = f"That was all I have about {topic}. Say, tell me a story, for a different one."
                    break
                now, later = later[:CHOICES], later[CHOICES:]
                intro = "Then maybe one of these."
            else:
                intro = "Sorry, I did not understand. Say the number."
            message = "Ask me again when you know which story you want."
        await self._async_say_and_play(satellite, message, async_player(self.hass, satellite), pick, context)

    async def _async_say_and_play(
        self, satellite: str, message: str, player: str | None, pick: Pick | None, context: Context | None
    ) -> None:
        if message:
            await self._async_say(satellite, message, context)
        if player and pick:
            await self._async_play(satellite, player, pick, context)

    async def _async_say(self, satellite: str, message: str, context: Context | None) -> None:
        try:
            await self.hass.services.async_call(
                SATELLITE_DOMAIN,
                "announce",
                {ATTR_ENTITY_ID: satellite, "message": message, "preannounce": False},
                blocking=True,
                context=context,
            )
        except Exception as err:  # the story matters more
            _LOGGER.warning("Could not talk on %s: %s", satellite, err)

    async def _async_quiet(self, satellite: str, within: float) -> None:
        await async_wait_state(self.hass, satellite, lambda state: state.state == "idle", within)

    @callback
    def _background(self, job: Any) -> None:
        self.entry.async_create_background_task(self.hass, job, f"{DOMAIN} story")

    # Playing

    async def _async_play(self, satellite: str, player: str, pick: Pick, context: Context | None) -> None:
        self._latest[player] = pick.token
        await self._async_quiet(satellite, 15)
        async with self._locks.setdefault(player, asyncio.Lock()):
            if self._stopping or self._latest.get(player) != pick.token:
                return  # another story was asked for meanwhile
            # Watched from before it begins, so that it is noticed however late that is. The one before is watched until
            # then, because it goes on when this one does not start.
            for old in self._on(player):
                if old.loading:
                    self._drop(old)
            session = self._new_session(
                player=player,
                token=pick.token,
                url=pick.url,
                start=pick.start,
                expected=pick.seconds,
                note=pick.note,
            )
            await self._async_autoplay_off(player)
            state = self.hass.states.get(player)
            accepted = False
            # Podcast servers do not always answer in time, so twice.
            for _ in range(2):
                try:
                    await self._async_player(player, "play_media", self._play_data(state, pick.url), context)
                    accepted = True
                    break
                except Exception as err:  # whatever a player raises
                    _LOGGER.warning("%s did not play %s: %s", player, pick.url, err)
                    if session.plays_something_else():  # this one after all, or what somebody started meanwhile
                        break
            session.watch(accepted)
        try:
            async with asyncio.timeout(START_TIMEOUT if accepted else 0.2):
                await session.settled.wait()
                return
        except TimeoutError:
            pass
        # It can still come, and is watched then.
        session.accepted = False
        _LOGGER.warning("%s did not start %s", player, pick.url)
        if not session.plays_something_else():
            await self._async_say(satellite, "Sorry, the story did not start.", context)

    @staticmethod
    def _can(state: State | None, feature: IntFlag) -> bool:
        return state is not None and bool(state.attributes.get("supported_features", 0) & feature)

    def _play_data(self, state: State | None, url: str) -> dict[str, Any]:
        data: dict[str, Any] = {ATTR_MEDIA_CONTENT_ID: url, ATTR_MEDIA_CONTENT_TYPE: MediaType.MUSIC}
        if self._can(state, MediaPlayerEntityFeature.MEDIA_ENQUEUE):
            data[ATTR_MEDIA_ENQUEUE] = MediaPlayerEnqueue.REPLACE
        return data

    async def _async_player(
        self, player: str, service: str, data: dict[str, Any] | None = None, context: Context | None = None
    ) -> None:
        state = self.hass.states.get(player)
        if state is None or state.state == STATE_UNAVAILABLE:  # the action would do nothing, and not say so
            raise HomeAssistantError(f"{player} is not available")
        await self.hass.services.async_call(
            PLAYER_DOMAIN, service, {ATTR_ENTITY_ID: player, **(data or {})}, blocking=True, context=context
        )

    def _new_session(self, **data: Any) -> Session:
        session = Session(
            self.hass,
            on_start=self._started,
            on_change=self._changed,
            on_end=self._ended,
            is_guarded=self._is_guarded,
            is_next=self._is_next,
            **data,
        )
        self.sessions.append(session)
        self._save()
        return session

    def _on(self, player: str) -> list[Session]:
        return [session for session in self.sessions if session.player == player]

    @callback
    def _drop(self, session: Session) -> None:
        """Another one took its place."""
        self._note(session)
        session.close()
        self.sessions.remove(session)

    def _is_next(self, session: Session, state: State) -> bool:
        return any(other.may_be(state) for other in self._on(session.player) if other is not session)

    @callback
    def _started(self, session: Session) -> None:
        for old in self._on(session.player):
            if old is not session:
                self._drop(old)
        self.book.begin(session.note)
        self._save()
        if session.start_at and self._can(self.hass.states.get(session.player), MediaPlayerEntityFeature.SEEK):
            self._background(self._async_seek(session.player, session.start_at))

    async def _async_seek(self, player: str, seconds: int) -> None:
        """A player can only do that once it plays, so a second of the beginning is heard."""
        try:
            await self._async_player(player, "media_seek", {ATTR_MEDIA_SEEK_POSITION: seconds})
        except Exception as err:  # then from the beginning
            _LOGGER.warning("%s could not go to second %s: %s", player, seconds, err)

    @callback
    def _save_places(self) -> None:
        for session in self.sessions:
            self._note(session)

    @callback
    def _note(self, session: Session) -> None:
        if session.loading:
            return
        if session.heard:
            self.book.heard(session.token)
        else:
            self.book.stopped(session.token, session.place)

    @callback
    def _changed(self, session: Session) -> None:
        self._note(session)
        self._save()
        # Something short in between, such as a chime, needs no autoplay.
        self._settle_autoplay(session.player, ASIDE if session.aside else 0)

    @callback
    def _ended(self, session: Session, after: After) -> None:
        if session in self.sessions:
            self.sessions.remove(session)
        self._save()
        self._background(self._async_after(session.player, after))

    async def _async_after(self, player: str, after: After) -> None:
        if after != "nothing":
            await self._async_silence(player, stop=after == "stop")
        self._settle_autoplay(player)

    async def _async_silence(self, player: str, stop: bool) -> None:
        """Autoplay would follow a bedtime story with a pop song."""
        async with self._locks.setdefault(player, asyncio.Lock()):
            state = self.hass.states.get(player)
            steps = []
            if stop:
                steps.append("media_stop" if self._can(state, MediaPlayerEntityFeature.STOP) else "media_pause")
            elif state is None or state.state == MediaPlayerState.PLAYING or self._on(player):
                return  # somebody just started something, or it is about an older story
            if self._can(state, MediaPlayerEntityFeature.CLEAR_PLAYLIST):
                steps.append("clear_playlist")
            for service in steps:
                for _ in range(SILENCE_TRIES):
                    if any(session.accepted or not session.loading for session in self._on(player)):
                        return  # another story took its place
                    try:
                        await self._async_player(player, service)
                        break
                    except Exception as err:  # a short loss of the connection
                        _LOGGER.warning("%s: %s failed: %s", player, service, err)
                        await asyncio.sleep(1)

    # Music Assistant's Autoplay is off as long as there is a story on the speaker, so that nothing can follow it.

    def _is_guarded(self, player: str) -> bool:
        """Whether nothing can start by itself after a story."""
        if (switch := async_autoplay(self.hass, player)) is None:
            return False
        if (state := self.hass.states.get(switch)) and state.state in (STATE_ON, STATE_OFF):
            return state.state == STATE_OFF
        return player in self._autoplay  # not there for a moment after a restart

    async def _async_autoplay_off(self, player: str) -> None:
        switch = async_autoplay(self.hass, player)
        if switch is None or not self.hass.states.is_state(switch, STATE_ON):
            return
        self._autoplay.add(player)
        self._save()
        try:
            await self._async_switch(switch, SERVICE_TURN_OFF)
        except Exception as err:  # then it is guessed what is autoplay
            _LOGGER.warning("Could not switch off %s: %s", switch, err)

    async def _async_switch(self, switch: str, service: str) -> None:
        await self.hass.services.async_call(SWITCH_DOMAIN, service, {ATTR_ENTITY_ID: switch}, blocking=True)

    @callback
    def _settle_autoplay(self, player: str, after: float = 0) -> None:
        """Switch it as it has to be, after so many seconds."""
        if timer := self._timers.pop(player, None):
            timer()
        if self._stopping:
            return
        if not after:
            self._background(self._async_settle_autoplay(player))
            return

        @callback
        def due(_now: datetime) -> None:
            self._timers.pop(player, None)
            self._settle_autoplay(player)

        self._timers[player] = async_call_later(self.hass, after, due)

    async def _async_settle_autoplay(self, player: str) -> None:
        async with self._locks.setdefault(player, asyncio.Lock()):
            if any(not session.aside for session in self._on(player)):
                if player not in self._autoplay:  # else somebody who switched it on wants that
                    await self._async_autoplay_off(player)
                return
            if player not in self._autoplay:
                return
            if switch := async_autoplay(self.hass, player):
                state = self.hass.states.get(switch)
                if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                    self._settle_autoplay(player, RETRY)
                    return
                if state.state == STATE_OFF:
                    try:
                        await self._async_switch(switch, SERVICE_TURN_ON)
                    except Exception as err:
                        _LOGGER.warning("Could not switch on %s: %s", switch, err)
                        self._settle_autoplay(player, RETRY)
                        return
            self._autoplay.discard(player)
            self._save()


async def async_forget(hass: HomeAssistant) -> None:
    """The integration was removed: nothing stays behind."""
    store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN)
    for player in (await store.async_load() or {}).get("autoplay", []):
        if switch := async_autoplay(hass, player):
            try:
                await hass.services.async_call(SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: switch}, blocking=True)
            except Exception as err:
                _LOGGER.warning("Could not switch on %s: %s", switch, err)
    await store.async_remove()
    await Store(hass, 1, f"{DOMAIN}.stories").async_remove()
