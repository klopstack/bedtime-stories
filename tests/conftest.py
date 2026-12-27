"""A house with one voice assistant, one speaker and two shows."""

from __future__ import annotations

from collections import namedtuple
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.components import conversation
from homeassistant.components.media_player import MediaPlayerEntityFeature as Feature
from homeassistant.core import Context, HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.bedtime_stories.const import DOMAIN

from .test_stories import feed, item

SATELLITE = "assist_satellite.bedroom"
PLAYER = "media_player.bedroom"
FEEDS = {
    "https://a": feed(
        item("The Barn", url="https://pod/barn1.mp3"),
        item("The Barn Part 2", url="https://pod/barn2.mp3"),
        item("The Barn Part 3", url="https://pod/barn3.mp3"),
    ),
    "https://b": feed(item("The Fox", url="https://pod/fox.mp3")),
}
ALL = Feature.PLAY_MEDIA | Feature.STOP | Feature.PAUSE | Feature.SEEK | Feature.CLEAR_PLAYLIST | Feature.MEDIA_ENQUEUE


class Speaker:
    """Behaves as a Music Assistant player."""

    def __init__(self, hass: HomeAssistant, entity_id: str = PLAYER, features: Feature = ALL) -> None:
        self.hass, self.entity_id, self.features = hass, entity_id, features
        self.calls: list[tuple[str, object]] = []
        self.fail = 0
        self.slow = False
        self.hold = None
        self.tells_address = True
        self.length = 900
        self.set("idle")

    def set(self, state: str, **attributes) -> None:
        self.hass.states.async_set(
            self.entity_id, state, {"supported_features": self.features, "repeat": "off", **attributes}
        )

    def plays(self, url: str, position: float = 0, state: str = "playing") -> None:
        attributes = {
            "media_title": url.rsplit("/", 1)[-1],
            "media_duration": self.length,
            "media_position": int(position),
            "media_position_updated_at": dt_util.utcnow(),
        }
        if self.tells_address:
            attributes["media_content_id"] = f"builtin://track/{url}"
        self.url, self.position = url, position
        self.set(state, **attributes)

    async def call(self, call) -> None:
        if self.hold and call.service == "media_stop":
            await self.hold.wait()
        self.calls.append((call.service, call.data.get("media_content_id", call.data.get("seek_position"))))
        if call.service == "play_media":
            if self.fail:
                self.fail -= 1
                raise HomeAssistantError("the podcast server did not answer")
            if not self.slow:
                self.plays(call.data["media_content_id"])
        elif call.service == "media_seek":
            self.plays(self.url, call.data["seek_position"])
        elif self.fail:
            self.fail -= 1
            raise HomeAssistantError("no connection")
        elif call.service in ("media_stop", "clear_playlist"):
            self.set("idle")

    @property
    def played(self) -> list[object]:
        return [what for service, what in self.calls if service == "play_media"]

    @property
    def services(self) -> list[str]:
        return [service for service, _ in self.calls]


class Autoplay:
    """Music Assistant's switch for a player."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass, self.calls, self.fail = hass, [], 0
        er.async_get(hass).async_get_or_create(
            "switch", "music_assistant", "1_queue_autoplay", suggested_object_id="bedroom_autoplay"
        )
        self.set("on")
        for service in ("turn_on", "turn_off"):
            hass.services.async_register("switch", service, self.call)

    def set(self, state: str) -> None:
        self.hass.states.async_set("switch.bedroom_autoplay", state)

    @property
    def state(self) -> str:
        return self.hass.states.get("switch.bedroom_autoplay").state

    async def call(self, call) -> None:
        self.calls.append(call.service)
        if self.fail:
            self.fail -= 1
            raise HomeAssistantError("no connection")
        self.set(call.service.removeprefix("turn_"))


House = namedtuple("House", "speaker said answers say wait entry who")


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir):
    """A folder that can be written to."""
    return hass_tmp_config_dir


@pytest.fixture
def feeds():
    """The feeds by address. An exception is raised."""
    return dict(FEEDS)


@pytest.fixture(autouse=True)
def web(feeds, aioclient_mock):
    """The podcasts."""

    async def answer(method, url, data):
        from pytest_homeassistant.test_util.aiohttp import AiohttpClientMockResponse

        body = feeds.get(str(url).rstrip("/"))
        if isinstance(body, Exception):
            raise body
        return AiohttpClientMockResponse(method, url, response=body or b"", status=200 if body else 404)

    for url in (*FEEDS, "https://new", "https://empty"):
        aioclient_mock.get(url, side_effect=answer)
    return aioclient_mock


@pytest.fixture
def entry(hass):
    """The settings."""
    out = MockConfigEntry(
        domain=DOMAIN,
        title="Bedtime Stories",
        options={"shortest_minutes": 4, "longest_minutes": 26},
        subentries_data=[
            {"subentry_type": "show", "title": name, "unique_id": None, "data": {"feed": url}}
            for name, url in (("A", "https://a"), ("B", "https://b"))
        ],
    )
    out.add_to_hass(hass)
    return out


@pytest.fixture
def autoplay(hass, house):
    """With this one nothing starts by itself while it is off."""
    return Autoplay(hass)


@pytest.fixture
async def house(hass: HomeAssistant, entry, freezer):
    """Everything, with somebody who talks."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    assert await async_setup_component(hass, "assist_satellite", {})
    assert await async_setup_component(hass, "media_player", {})
    other = MockConfigEntry(domain="test")
    other.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("test", "1")}, name="Bedroom"
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "assist_satellite", "test", "1", suggested_object_id="bedroom", device_id=device.id, config_entry=other
    )
    registry.async_get_or_create("media_player", "music_assistant", "1", suggested_object_id="bedroom")
    hass.states.async_set(SATELLITE, "idle", {"supported_features": 3})

    speaker = Speaker(hass)
    for service in ("play_media", "media_seek", "media_stop", "media_pause", "clear_playlist"):
        hass.services.async_register("media_player", service, speaker.call)

    said: list[str] = []
    answers: list[str | None] = []
    who: list[str | None] = [None]

    async def announce(call):
        said.append(call.data["message"])

    async def ask(call):
        said.append(call.data["question"])
        if (answer := answers.pop(0)) is None:
            raise HomeAssistantError("No answer")
        return {"id": None, "sentence": answer, "slots": {}}

    hass.services.async_register("assist_satellite", "announce", announce)
    hass.services.async_register("assist_satellite", "ask_question", ask, supports_response=SupportsResponse.ONLY)
    hass.services.async_register(
        "speaker_id", "get_speaker", lambda call: {"person": who[0]}, supports_response=SupportsResponse.ONLY
    )

    async def say(text: str) -> str:
        result = await conversation.async_converse(
            hass, text, None, Context(), language="en", satellite_id=SATELLITE, device_id=device.id
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        return result.response.speech.get("plain", {}).get("speech", "")

    async def wait(seconds: float, step: float = 30) -> None:
        while seconds > 0:
            freezer.tick(timedelta(seconds=min(step, seconds)))
            seconds -= step
            async_fire_time_changed(hass)
            await hass.async_block_till_done(wait_background_tasks=True)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # Always the serial first.
    with patch(
        "custom_components.bedtime_stories.stories.random.Random.choice", lambda _self, found: found[0], create=True
    ):
        yield House(speaker, said, answers, say, wait, entry, who)
    if entry.state.recoverable and hass.config_entries.async_get_entry(entry.entry_id):
        await hass.config_entries.async_unload(entry.entry_id)
