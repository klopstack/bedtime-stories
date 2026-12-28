"""Whole conversations, and what happens on the speaker."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.components.llm import async_get_tools
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.llm import LLMContext, ToolInput
from pytest_homeassistant.common import async_fire_time_changed

from .conftest import PLAYER, SATELLITE, Speaker
from .test_stories import feed, item

ONE, TWO, FOX = "https://pod/barn1.mp3", "https://pod/barn2.mp3", "https://pod/fox.mp3"
POP = "https://pod/pop.mp3"
QUESTION = "Do you want a new story, or do you want to keep going with The Barn?"


def place(house):
    """Where the only session is."""
    return house.entry.runtime_data.sessions[-1].place


async def test_one_story_and_then_silence(hass, house):
    assert await house.say("tell me a story") == "Playing The Barn, part 1, from A."
    assert house.speaker.calls == [("play_media", ONE)]
    await house.wait(890)
    assert house.speaker.services == ["play_media"]
    await house.wait(9, 1)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]
    assert not house.entry.runtime_data.sessions
    assert (house.said, house.answers) == ([], [])


async def test_stopped_and_on_again(hass, house):
    house.who[0] = "person.anna"
    await house.say("tell me a bedtime story")
    await house.wait(400)
    house.speaker.plays(ONE, 400, "paused")
    await house.wait(600)
    house.speaker.set("idle")
    house.answers.append("Keep going.")
    assert await house.say("Tell me a story.") == ""
    assert house.said == [QUESTION, "Playing The Barn, part 1, from where you left off."]
    assert house.speaker.calls[-2:] == [("play_media", ONE), ("media_seek", 370)]
    assert place(house) == pytest.approx(370, abs=1)
    # The other child gets one that was not told yet, without a question.
    house.who[0] = "person.tom"
    assert await house.say("tell me a story") == "Playing The Fox, from B."


@pytest.mark.parametrize(
    ("answer", "last", "played"),
    [
        ("a new one", "Playing The Fox, from B.", FOX),
        ("the next part", "Playing The Barn, part 2, from A.", TWO),
        ("no thank you", "Okay.", ONE),
        ("banana", "Sorry, I did not understand. Say, tell me a new story, or, keep going with the story.", ONE),
        (None, QUESTION, ONE),
        ("", QUESTION, ONE),
    ],
)
async def test_answers(hass, house, answer, last, played):
    await house.say("tell me a story")
    await house.wait(400)
    house.speaker.set("idle")
    house.answers.append(answer)
    await house.say("tell me a story")
    assert (house.said[0], house.said[-1], house.speaker.played[-1]) == (QUESTION, last, played)


async def test_next_part_after_a_finished_one(hass, house):
    await house.say("tell me a story")
    await house.wait(850)
    house.speaker.set("idle")
    house.answers.append("yes")
    await house.say("tell me a story")
    assert house.said[0] == "Do you want a new story, or do you want to hear the next part of The Barn?"
    assert house.speaker.played[-1] == TWO
    assert await house.say("the next part") == "Playing The Barn, part 2, from A."  # hardly begun


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("tell me a story about the fox", "Playing The Fox, from B."),
        ("tell me a story about foxes please", "Playing The Fox, from B."),
        ("tell us a new story", "Playing The Barn, part 1, from A."),
        (
            "tell me a story about whales",
            "I don't have a story about whales. Say, tell me a story, for a different one.",
        ),
        ("play the next part", "There is no next part. Say, tell me a story, for a different one."),
        ("keep going with the story", "There is no story to go on with. Say, tell me a story."),
        ("bedtime story", "Playing The Barn, part 1, from A."),
    ],
)
async def test_sentences(hass, house, text, want):
    assert await house.say(text) == want


async def test_autoplay_is_silenced_and_a_person_is_not(hass, house):
    await house.say("tell me a story")
    house.speaker.plays(ONE, 897.5)
    house.speaker.plays(POP)
    await house.wait(1)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]

    await house.say("tell me a new story")
    await house.wait(300)
    house.speaker.plays(POP)
    await house.wait(700)
    assert house.speaker.services[3:] == ["play_media"]
    assert hass.states.get(PLAYER).state == "playing"
    house.answers.append(None)
    await house.say("tell me a story")
    assert "The Fox" in house.said[-1]


async def test_a_pause_does_not_count(hass, house):
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.plays(ONE, 300, "paused")
    before = hass.states.get(PLAYER).attributes["media_position_updated_at"]
    await house.wait(3000)
    # A player that still gives the time from before the pause
    house.speaker.set(
        "playing",
        media_content_id=ONE,
        media_duration=900,
        media_position=300,
        media_position_updated_at=before,
    )
    await house.wait(500)
    assert house.speaker.services == ["play_media"]
    assert place(house) == pytest.approx(800, abs=1)
    await house.wait(99, 1)
    assert house.speaker.services[1:] == ["media_stop", "clear_playlist"]


async def test_a_new_story_near_the_end_is_not_autoplay(hass, house):
    await house.say("tell me a story")
    house.speaker.plays(ONE, 897)
    await house.say("tell me a story about the fox")
    assert house.speaker.services == ["play_media", "play_media"]
    await house.wait(5, 1)
    assert hass.states.get(PLAYER).state == "playing"


async def restart(hass, house, away=0.0):
    """Home Assistant is restarted: at first the player is not there."""
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    now = hass.states.get(PLAYER)
    house.speaker.set("unavailable")
    assert await hass.config_entries.async_setup(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.wait(away)
    return now


async def test_silence_also_after_a_restart(hass, house):
    await house.say("tell me a story")
    await house.wait(300)
    now = await restart(hass, house, 60)
    assert place(house) == pytest.approx(300, abs=1)
    hass.states.async_set(PLAYER, now.state, now.attributes)
    assert place(house) == pytest.approx(360, abs=1)
    await house.wait(539, 1)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]


@pytest.mark.parametrize(("away", "stopped"), [(610, True), (300, False), (5000, False)])
async def test_the_story_ended_during_the_restart(hass, house, away, stopped):
    """Something else plays when the player is back."""
    await house.say("tell me a story")
    await house.wait(300)
    await restart(hass, house, away)
    house.speaker.plays(POP)
    await house.wait(200)
    assert ("media_stop" in house.speaker.services) == stopped


async def test_music_after_a_power_cut_is_from_a_person(hass, house):
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.set("unavailable")
    await house.wait(700)
    house.speaker.plays(POP)
    await house.wait(200)
    assert house.speaker.services == ["play_media"]
    assert house.entry.runtime_data.book.offer("nobody", SATELLITE).unfinished


async def test_a_gap_before_autoplay(hass, house):
    await house.say("tell me a story")
    house.speaker.plays(ONE, 897)
    house.speaker.set("idle")
    await house.wait(4, 1)
    house.speaker.plays(POP)
    await house.wait(1)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]


async def test_something_in_between(hass, house):
    """A doorbell, or a parent who plays a song and then goes on."""
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.plays(POP)
    await house.wait(200)
    house.speaker.plays(ONE, 300)
    assert place(house) == pytest.approx(300, abs=1)
    await house.wait(599, 1)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]


@pytest.fixture
def slow(house):
    """The podcast server takes its time: play_media returns before there is anything."""
    return house.speaker


async def begin(hass, house, *args):
    """Ask, without waiting until it plays."""
    await house.entry.runtime_data.async_tell(SATELLITE, "nobody", *args)
    await hass.async_block_till_done()


async def test_music_while_a_story_is_loading(hass, house, slow):
    await house.say("tell me a story")
    await house.wait(400)
    slow.set("idle")
    slow.slow = True
    await begin(hass, house, "continue")
    slow.plays(POP)
    await house.wait(2000)
    assert slow.services == ["play_media", "play_media"]
    assert house.entry.runtime_data.book.places[SATELLITE]["stopped"] == pytest.approx(400, abs=1)


async def test_two_requests_at_once(hass, house, slow):
    slow.slow = True
    await begin(hass, house, "new", "barn")
    await begin(hass, house, "new", "fox")
    slow.plays(FOX)
    await house.wait(400)
    assert [(s.url, s.loading) for s in house.entry.runtime_data.sessions] == [(FOX, False)]
    assert house.entry.runtime_data.book.played == ["B/thefox/1/1"]
    assert list(house.entry.runtime_data.book.places) == [f"{SATELLITE} whole"]


async def tick(hass, freezer, seconds):
    """Time passes, also for what is still waiting."""
    for _ in range(seconds):
        freezer.tick(1)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


async def test_a_late_start(hass, house, slow, freezer):
    slow.slow = True
    await begin(hass, house, "new")
    await tick(hass, freezer, 28)
    assert house.said == []
    await tick(hass, freezer, 4)
    assert house.said == ["Sorry, the story did not start."]
    slow.plays(ONE)
    await house.wait(899, 1)
    assert slow.services == ["play_media", "media_stop", "clear_playlist"]


async def test_restart_while_loading(hass, house, slow):
    slow.slow = True
    await begin(hass, house, "new")
    await restart(hass, house)
    slow.plays(ONE)
    await house.wait(899, 1)
    assert slow.services == ["play_media", "media_stop", "clear_playlist"]


async def test_on_with_a_story_that_plays(hass, house, slow):
    """The old sound is still there for a moment. Only the new one goes to the place."""
    slow.slow = False
    await house.say("tell me a story")
    await house.wait(400)
    slow.plays(ONE, 400)
    slow.slow = True
    await begin(hass, house, "continue")
    slow.plays(ONE, 401)
    await hass.async_block_till_done()
    assert "media_seek" not in slow.services
    slow.plays(ONE, 0)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert slow.calls[-1] == ("media_seek", 370)


async def test_a_player_that_cannot_go_to_a_place(hass, house):
    await house.say("tell me a story")
    await house.wait(400)
    house.speaker.features = MediaPlayerEntityFeature.PLAY_MEDIA
    house.speaker.set("idle")
    assert await house.say("keep going with the story") == "Playing The Barn, part 1, from A."


async def test_another_address_for_a_show(hass, house, feeds):
    feeds["https://new"] = feed(item("The Whale", url="https://pod/whale.mp3"))
    show = next(iter(house.entry.subentries.values()))
    hass.config_entries.async_update_subentry(house.entry, show, data={"feed": "https://new"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await house.say("tell me a story about a whale") == "Playing The Whale, from A."
    assert (await house.say("tell me a story about a barn")).startswith("I don't have")


async def test_a_strange_feed(hass, house, feeds):
    feeds["https://a"] = b'<?xml version="1.0" encoding="made-up"?><rss/>'
    feeds["https://b"] = feed(item("The Owl"))
    await house.entry.runtime_data.async_refresh()
    assert await house.say("tell me a story about an owl") == "Playing The Owl, from B."


async def test_a_speaker_without_power_has_not_finished(hass, house):
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.set("unavailable")
    await house.wait(5000)
    house.speaker.set("idle")
    house.answers.append("yes")
    await house.say("tell me a story")
    assert house.said[0] == QUESTION
    assert house.speaker.calls[-1] == ("media_seek", 270)


async def test_the_place_is_saved_when_home_assistant_stops(hass, house, hass_storage):
    await house.say("tell me a story")
    await house.wait(300)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done(wait_background_tasks=True)
    saved = hass_storage["bedtime_stories"]["data"]
    assert saved["places"][SATELLITE]["stopped"] == pytest.approx(300, abs=1)
    assert saved["sessions"][0]["player"] == PLAYER


async def test_a_second_try(hass, house, freezer):
    house.speaker.fail = 1
    await house.say("tell me a story")
    assert (house.speaker.played, house.said) == ([ONE, ONE], [])
    house.speaker.set("idle")
    house.speaker.fail = 2
    await begin(hass, house, "new")
    await tick(hass, freezer, 2)
    assert house.said == ["Sorry, the story did not start."]
    # It did after all.
    house.speaker.plays(FOX)
    await house.wait(899, 1)
    assert house.speaker.services[-2:] == ["media_stop", "clear_playlist"]


async def test_waits_for_the_answer_to_be_spoken(hass, house):
    hass.states.async_set(SATELLITE, "responding", {"supported_features": 3})
    from homeassistant.components import conversation

    await conversation.async_converse(hass, "tell me a story", None, Context(), language="en", satellite_id=SATELLITE)
    await hass.async_block_till_done()
    assert house.speaker.calls == []
    hass.states.async_set(SATELLITE, "idle", {"supported_features": 3})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.speaker.played == [ONE]


async def test_a_player_that_does_not_tell_what_it_plays(hass, house):
    """Without the address, the length and going to a place."""
    house.speaker.features = MediaPlayerEntityFeature.PLAY_MEDIA | MediaPlayerEntityFeature.STOP
    house.speaker.tells_address = False
    house.speaker.length = None
    house.speaker.set("idle")
    teller = house.entry.runtime_data
    task = hass.async_create_task(teller.async_tell(SATELLITE, "nobody", "new"))
    await hass.async_block_till_done()
    assert (await task).startswith("Playing The Barn")
    await house.wait(8, 1)
    await house.wait(200)
    house.speaker.set("idle")
    await house.wait(1)
    assert teller.book.offer("nobody", SATELLITE).unfinished
    assert 190 < teller.book.places[SATELLITE]["stopped"] < 215


@pytest.mark.parametrize(("text", "url"), [("tell me a new story", FOX), ("keep going with the story", ONE)])
async def test_the_old_story_goes_on_when_the_new_one_fails(hass, house, freezer, text, url):
    teller = house.entry.runtime_data
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.plays(ONE, 300)
    house.speaker.fail = 2
    await begin(hass, house, "new" if url == FOX else "continue")
    await tick(hass, freezer, 2)
    assert house.said == ["Sorry, the story did not start."]
    assert teller.book.played == ["A/thebarn/1/1"]
    await house.wait(300)
    assert teller.book.places[SATELLITE]["stopped"] > 400
    await house.wait(300, 1)
    assert "media_stop" in house.speaker.services


async def test_the_old_story_is_silenced_when_the_new_one_never_comes(hass, house, freezer):
    """The player agreed, but nothing happened."""
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.slow = True
    await begin(hass, house, "new", "fox")
    await tick(hass, freezer, 32)
    assert house.said == ["Sorry, the story did not start."]
    assert house.entry.runtime_data.book.played == ["A/thebarn/1/1"]
    await house.wait(566, 1)
    house.speaker.plays(POP)
    await house.wait(10, 1)
    assert "media_stop" in house.speaker.services


async def test_the_next_part_twice_and_it_fails(hass, house, freezer):
    book = house.entry.runtime_data.book
    await house.say("tell me a story")
    await house.wait(300)
    hass.states.async_set(SATELLITE, "responding", {"supported_features": 3})
    await begin(hass, house, "next")
    await begin(hass, house, "next")
    house.speaker.fail = 2
    hass.states.async_set(SATELLITE, "idle", {"supported_features": 3})
    await tick(hass, freezer, 3)
    await house.wait(200)
    assert book.played == ["A/thebarn/1/1"]
    assert book.places[SATELLITE]["stopped"] > 450


async def test_it_starts_after_all(hass, house, freezer):
    house.speaker.fail = 2
    await begin(hass, house, "new", "barn")
    await tick(hass, freezer, 2)
    assert house.entry.runtime_data.book.played == []
    house.speaker.plays(ONE)
    await house.wait(400)
    house.speaker.set("idle")
    assert house.entry.runtime_data.book.offer("nobody", SATELLITE).unfinished
    assert house.entry.runtime_data.book.played == ["A/thebarn/1/1"]


async def test_failed_requests_do_not_count_as_refused(hass, house, freezer):
    await house.say("tell me a story")
    await house.wait(400)
    house.speaker.set("idle")
    house.speaker.fail = 6
    for _ in range(3):
        await begin(hass, house, "new")
        await tick(hass, freezer, 2)
    assert house.entry.runtime_data.book.offer("nobody", SATELLITE)


async def test_an_older_story_is_not_removed(hass, house, freezer):
    """The request that failed is given up while the old story is paused."""
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.plays(ONE, 300, "paused")
    house.speaker.fail = 2
    await begin(hass, house, "new", "fox")
    await tick(hass, freezer, 2)
    await house.wait(700)
    assert "clear_playlist" not in house.speaker.services
    assert len(house.entry.runtime_data.sessions) == 1


async def test_a_speaker_that_is_away(hass, house, freezer):
    """Home Assistant would skip the action without an error."""
    pick = house.entry.runtime_data.book.pick("nobody", SATELLITE, "new")
    house.speaker.set("unavailable")
    job = hass.async_create_task(house.entry.runtime_data._async_play(SATELLITE, PLAYER, pick, None))
    await tick(hass, freezer, 2)
    await job
    assert house.speaker.calls == []
    assert house.said == ["Sorry, the story did not start."]


async def test_silence_after_the_connection_is_back(hass, house, freezer):
    await house.say("tell me a story")
    house.speaker.fail = 1
    house.speaker.plays(ONE, 899)
    house.speaker.set("unavailable")
    await tick(hass, freezer, 5)
    house.speaker.plays(POP)
    await tick(hass, freezer, 3)
    assert house.speaker.services[-2:] == ["media_stop", "clear_playlist"]


async def test_a_new_name_is_saved(hass, house, hass_storage):
    await house.say("tell me a story")
    await house.wait(400)
    for session in list(house.entry.runtime_data.sessions):
        session._end("nothing")
    show = next(iter(house.entry.subentries.values()))
    hass.config_entries.async_update_subentry(house.entry, show, title="Alpha")
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.wait(5)
    assert hass_storage["bedtime_stories"]["data"]["places"][SATELLITE]["show"] == "Alpha"


async def test_not_cut_off_when_it_could_not_go_to_its_place(hass, house):
    await house.say("tell me a story")
    await house.wait(400)
    house.speaker.set("idle")
    hass.services.async_remove("media_player", "media_seek")
    await house.say("keep going with the story")
    attributes = dict(hass.states.get(PLAYER).attributes)
    await house.wait(1)
    house.speaker.set("idle")
    await house.wait(1)
    house.speaker.set("playing", **attributes)
    await house.wait(800, 5)
    assert "media_stop" not in house.speaker.services


# With Music Assistant's switch nothing has to be guessed.


async def test_autoplay_is_off_during_a_story(hass, house, autoplay):
    await house.say("tell me a story")
    assert (autoplay.calls, autoplay.state) == (["turn_off"], "off")
    await house.wait(899, 1)
    assert house.speaker.services == ["play_media"]  # not cut off
    house.speaker.set("idle")
    await house.wait(20, 1)
    assert house.speaker.services == ["play_media", "clear_playlist"]
    assert (autoplay.calls, autoplay.state) == (["turn_off", "turn_on"], "on")
    assert house.entry.runtime_data.sessions == []


async def test_a_story_longer_or_shorter_than_the_player_said(hass, house, autoplay):
    await house.say("tell me a story")
    await house.wait(1000, 5)
    assert house.speaker.services == ["play_media"]
    house.speaker.set("idle")
    await house.wait(20, 1)
    assert autoplay.state == "on"
    await house.say("tell me a new story")
    await house.wait(860, 5)
    house.speaker.set("idle")
    await house.wait(20, 1)
    assert autoplay.state == "on"
    assert house.speaker.services == ["play_media", "clear_playlist"] * 2


async def test_music_of_a_person_near_the_end_goes_on(hass, house, autoplay):
    """And it gets its autoplay back."""
    await house.say("tell me a story")
    house.speaker.plays(ONE, 897)
    house.speaker.plays(POP)
    await house.wait(200, 5)
    assert house.speaker.services == ["play_media"]
    assert autoplay.state == "on"


async def test_something_short_in_between_changes_nothing(hass, house, autoplay):
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.plays("https://pod/chime.mp3")
    await house.wait(20, 5)
    house.speaker.plays(ONE, 300)
    await house.wait(200)
    assert autoplay.calls == ["turn_off"]
    # Something long, and then the story again
    house.speaker.plays(POP)
    await house.wait(90, 5)
    assert autoplay.state == "on"
    house.speaker.plays(ONE, 500)
    await house.wait(5, 5)
    assert autoplay.state == "off"


async def test_autoplay_stays_off_for_a_stopped_story(hass, house, autoplay):
    """ "Resume" plays the rest, and then it has to be quiet."""
    await house.say("tell me a story")
    await house.wait(300)
    house.speaker.plays(ONE, 300, "idle")
    await house.wait(12 * 3600, 600)
    assert autoplay.state == "off"
    await house.wait(2 * 3600, 600)
    assert autoplay.state == "on"
    assert house.speaker.services == ["play_media", "clear_playlist"]


async def test_autoplay_over_a_restart(hass, house, autoplay):
    await house.say("tell me a story")
    await house.wait(300)
    autoplay.set("unavailable")
    await restart(hass, house, 610)
    house.speaker.plays(POP)  # not a guess any more
    await house.wait(100, 5)
    assert "media_stop" not in house.speaker.services
    autoplay.set("off")
    await house.wait(100, 5)
    assert autoplay.state == "on"


async def test_autoplay_that_was_off_stays_off(hass, house, autoplay):
    autoplay.set("off")
    await house.say("tell me a story")
    house.speaker.plays(ONE, 899)
    house.speaker.set("idle")
    await house.wait(100, 5)
    assert (autoplay.calls, autoplay.state) == ([], "off")


async def test_a_switch_that_fails(hass, house, autoplay):
    autoplay.fail = 1
    await house.say("tell me a story")
    house.speaker.plays(ONE, 899)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]
    await house.say("tell me a new story")
    autoplay.fail = 1
    house.speaker.set("idle")
    assert autoplay.state == "off"
    for session in list(house.entry.runtime_data.sessions):
        session._end("nothing")
    await house.wait(130, 5)
    assert autoplay.state == "on"


async def test_a_repeated_queue_is_stopped(hass, house, autoplay):
    await house.say("tell me a story")
    house.speaker.plays(ONE, 899)
    attributes = {**hass.states.get(PLAYER).attributes, "repeat": "all"}
    hass.states.async_set(PLAYER, "playing", attributes)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]


async def test_removed(hass, house, autoplay, hass_storage):
    await house.say("tell me a story")
    assert await hass.config_entries.async_remove(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert autoplay.state == "on"
    assert not [key for key in hass_storage if key.startswith("bedtime_stories")]


async def test_a_new_story_while_the_old_one_ends(hass, house):
    """The new one is not taken for autoplay."""
    await house.say("tell me a story")
    house.speaker.plays(ONE, 897)
    house.speaker.slow = True
    await begin(hass, house, "new", "fox")
    house.speaker.plays(FOX)
    await house.wait(300)
    assert house.speaker.services == ["play_media", "play_media"]


async def test_an_old_position_after_a_moment_without_sound(hass, house):
    await house.say("tell me a story")
    attributes = dict(hass.states.get(PLAYER).attributes)
    await house.wait(500)
    house.speaker.set("buffering", **attributes)
    await house.wait(1)
    house.speaker.set("playing", **attributes)
    await house.wait(100)
    house.speaker.set("playing", **attributes, volume_level=0.2)
    assert place(house) == pytest.approx(600, abs=1)
    await house.wait(299, 1)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]


async def test_a_new_story_while_the_speaker_is_silenced(hass, house):
    await house.say("tell me a story")
    house.speaker.hold = asyncio.Event()
    house.speaker.plays(ONE, 899)
    await hass.async_block_till_done()
    await begin(hass, house, "new", "fox")
    house.speaker.hold.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist", "play_media"]
    assert hass.states.get(PLAYER).state == "playing"


async def test_silence_is_tried_again(hass, house, freezer):
    await house.say("tell me a story")
    house.speaker.fail = 3
    house.speaker.plays(ONE, 899)
    house.speaker.plays(POP)
    await tick(hass, freezer, 6)
    assert house.speaker.services[1:] == ["media_stop"] * 4 + ["clear_playlist"]


async def test_paused_just_before_the_end(hass, house):
    await house.say("tell me a story")
    house.speaker.plays(ONE, 896, "paused")
    await house.wait(300)
    house.speaker.plays(ONE, 896)
    await house.wait(4, 1)
    assert house.speaker.services == ["play_media", "media_stop", "clear_playlist"]


async def test_another_name_for_a_show(hass, house):
    await house.say("tell me a story")
    await house.wait(400)
    house.speaker.set("idle")
    show = next(iter(house.entry.subentries.values()))
    hass.config_entries.async_update_subentry(house.entry, show, title="Alpha")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await house.say("keep going with the story") == "Playing The Barn, part 1, from where you left off."
    assert await house.say("tell me a new story") == "Playing The Fox, from B."


async def test_a_satellite_that_cannot_ask(hass, house):
    await house.say("tell me a story")
    await house.wait(400)
    house.speaker.set("idle")
    hass.states.async_set(SATELLITE, "idle", {"supported_features": 1})
    assert await house.say("tell me a story") == "Playing The Fox, from B."


async def test_a_player_that_is_off_when_silent(hass, house):
    """It can go to a place only while it plays."""
    await house.say("tell me a story")
    await house.wait(400)
    features = house.speaker.features
    house.speaker.features = MediaPlayerEntityFeature.PLAY_MEDIA
    house.speaker.set("off")
    house.speaker.features = features
    assert await house.say("keep going with the story") == "Playing The Barn, part 1, from A."
    assert house.speaker.calls[-1] == ("media_seek", 370)


async def test_changed_settings_while_waiting(hass, house):
    hass.states.async_set(SATELLITE, "responding", {"supported_features": 3})
    await begin(hass, house, "new")
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    hass.states.async_set(SATELLITE, "idle", {"supported_features": 3})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.speaker.calls == []


async def test_which_speaker(hass, house):
    """A label says which one."""
    kitchen = Speaker(hass, "media_player.kitchen")
    kitchen.set("idle", friendly_name="Kitchen Speakers")
    entity = er.async_get(hass).async_get(SATELLITE)
    label = lr.async_get(hass).async_create("Plays on: Kitchen")
    dr.async_get(hass).async_update_device(entity.device_id, labels={label.label_id})
    from custom_components.bedtime_stories.speakers import async_player

    assert async_player(hass, SATELLITE) == "media_player.kitchen"
    kitchen.set("unavailable", friendly_name="Kitchen Speakers")
    assert await house.say("tell me a story") == "I don't know which speaker to use."
    assert house.entry.runtime_data.book.played == []


async def test_a_renamed_satellite_keeps_its_player(hass, house):
    """Its own player gets the new name, too. The one in Music Assistant does not."""
    from custom_components.bedtime_stories.speakers import async_player

    entities, devices = er.async_get(hass), dr.async_get(hass)
    device_id = entities.async_get(SATELLITE).device_id
    own = entities.async_get_or_create("media_player", "esphome", "own", suggested_object_id="own")
    entities.async_update_entity(own.entity_id, device_id=device_id)
    house.speaker.set("idle", friendly_name="Bedroom")
    mine = Speaker(hass, own.entity_id)
    mine.set("idle", friendly_name="Bedroom")
    assert async_player(hass, SATELLITE) == PLAYER
    devices.async_update_device(device_id, name_by_user="Anna's Speaker")
    mine.set("idle", friendly_name="Anna's Speaker")
    assert async_player(hass, SATELLITE) == PLAYER
    house.speaker.set("unavailable", friendly_name="Bedroom")
    assert async_player(hass, SATELLITE) == own.entity_id
    house.speaker.set("off", friendly_name="Bedroom")
    assert async_player(hass, SATELLITE) == own.entity_id
    house.speaker.set("idle", friendly_name="Bedroom")
    # Its own player has another name: only when there is nothing else.
    devices.async_update_device(device_id, name_by_user=None)
    mine.set("idle", friendly_name="Bedroom Media Player")
    house.speaker.set("off", friendly_name="Bedroom")
    assert async_player(hass, SATELLITE) == PLAYER
    house.speaker.set("unavailable", friendly_name="Bedroom")
    assert async_player(hass, SATELLITE) == own.entity_id
    house.speaker.set("idle", friendly_name="Bedroom")
    # Another player with the same name, and no rename: as it was sorted.
    house.speaker.set("unavailable", friendly_name="Bedroom")
    mine.set("idle", friendly_name="Bedroom")
    Speaker(hass, "media_player.zz_cast").set("idle", friendly_name="Bedroom")
    assert async_player(hass, SATELLITE) == own.entity_id
    # Moved: the one with the new name wins, also when it is off.
    Speaker(hass, "media_player.office").set("off", friendly_name="Office")
    devices.async_update_device(device_id, name_by_user="Office")
    assert async_player(hass, SATELLITE) == "media_player.office"
    # Named after another player on purpose.
    Speaker(hass, "media_player.tv").set("idle", friendly_name="TV")
    devices.async_update_device(device_id, name_by_user="TV")
    assert async_player(hass, SATELLITE) == "media_player.tv"


@pytest.mark.parametrize("seek", [True, False])
@pytest.mark.parametrize("address", [True, False])
async def test_a_player_that_tells_it_a_moment_later(hass, house, address, seek):
    speaker = house.speaker
    if not seek:
        speaker.features = MediaPlayerEntityFeature.PLAY_MEDIA | MediaPlayerEntityFeature.PAUSE
    plays, speaker.tells_address = speaker.plays, address
    speaker.plays = lambda url, position=0, state="playing": speaker.set(state)
    await begin(hass, house, "new")
    await hass.async_block_till_done()
    plays(ONE, 1)
    await house.wait(300)
    session = house.entry.runtime_data.sessions[-1]
    assert not session.aside and session.place == pytest.approx(301, abs=3)
    # A long pause is still a pause.
    plays(ONE, 301, "paused")
    await house.wait(900)
    assert house.entry.runtime_data.sessions == [session]
    if seek:  # it is sent to the place only when it plays the story
        speaker.calls.clear()
        await begin(hass, house, "continue")
        await hass.async_block_till_done()
        assert speaker.services == ["play_media"]
        speaker.plays = plays
        plays(ONE, 0)
        await house.wait(2, 1)
        assert speaker.calls[-1] == ("media_seek", pytest.approx(271, abs=3))


@pytest.mark.parametrize("before", ["idle", "playing"])
async def test_a_player_that_tells_nothing(hass, house, before):
    """No address and no title: a voice satellite's own player. It says "playing", and that is all."""
    speaker = house.speaker
    speaker.features = MediaPlayerEntityFeature.PLAY_MEDIA | MediaPlayerEntityFeature.PAUSE
    speaker.plays = lambda url, position=0, state="playing": speaker.set(state)
    speaker.set(before)
    await house.say("tell me a story")
    await house.wait(400)
    assert house.said == [] and speaker.played == [ONE]
    speaker.set("paused")
    await house.wait(5)
    teller = house.entry.runtime_data
    assert teller.book.offer("nobody", SATELLITE).unfinished
    assert 380 < teller.book.places[SATELLITE]["stopped"] < 420
    # On with it: from the beginning, because it cannot go to a place.
    assert await house.say("keep going with the story") == "Playing The Barn, part 1, from A."
    await house.wait(200)
    speaker.set("paused")
    await house.wait(5)
    assert 180 < teller.book.places[SATELLITE]["stopped"] < 220
    # What it plays much later is something else.
    await house.wait(700)
    assert not teller.sessions


async def test_the_action(hass, house):
    data = {"satellite": SATELLITE, "topic": "fox", "person": "person.anna"}
    got = await hass.services.async_call("bedtime_stories", "tell_story", data, blocking=True, return_response=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert got == {"message": "Playing The Fox, from B."}
    assert (house.said, house.speaker.played) == (["Playing The Fox, from B."], [FOX])
    got = await hass.services.async_call("bedtime_stories", "refresh", {}, blocking=True, return_response=True)
    assert got == {"stories": {"A": 3, "B": 1}}


async def test_the_tool_for_an_assistant(hass, house):
    device = er.async_get(hass).async_get(SATELLITE).device_id

    def context(device_id):
        return LLMContext(platform="x", context=Context(), language="en", assistant="conversation", device_id=device_id)

    names = [tool.name for tool in (await async_get_tools(hass, context(None), "assist")).tools]
    assert "bedtime_stories__tell_story" not in names  # typed: there is no speaker
    tools = (await async_get_tools(hass, context(device), "assist")).tools
    tool = next(tool for tool in tools if tool.name == "bedtime_stories__tell_story")

    async def use(**args):
        result = await tool.async_call(hass, ToolInput(tool_name=tool.name, tool_args=args), context(device))
        await hass.async_block_till_done(wait_background_tasks=True)
        return result.data["message"]

    assert await use(topic="", how="") == "Playing The Barn, part 1, from A."
    await house.wait(300)
    house.answers.append("no")
    assert await use() == "One moment."
    assert house.said == [QUESTION, "Okay."]


async def test_a_feed_that_fails_keeps_its_stories(hass, house, feeds):
    feeds["https://a"] = TimeoutError()
    assert await house.entry.runtime_data.async_refresh() == {"A": 3, "B": 1}
    feeds["https://b"] = b"not xml"
    assert await house.entry.runtime_data.async_refresh() == {"A": 3, "B": 1}


async def test_no_feeds_at_first(hass, house, feeds):
    teller = house.entry.runtime_data
    teller._found = {}
    teller.book.stories = {}
    kept = dict(feeds)
    feeds.clear()
    assert await house.say("tell me a story") == "Sorry, I can't get to the stories right now."
    feeds.update(kept)
    assert await house.say("tell me a story") == "Playing The Barn, part 1, from A."


@pytest.fixture
def horses(feeds):
    """Four stories about horses, and one that only looks like it."""
    feeds["https://b"] = feed(
        item("The Stone Horse", url="https://pod/stone.mp3"),
        item("A Horse for Hire", url="https://pod/hire.mp3"),
        item("Tinkle the Pony", url="https://pod/tinkle.mp3"),
        item("The Farm", url="https://pod/farm.mp3", about="A horse makes friends."),
        item("The Hat", url="https://pod/hat.mp3", about="With Ann Bo (The Horse, Office Space) as the hat."),
    )
    with patch("custom_components.bedtime_stories.stories.random.Random.random", lambda _self: 0.0, create=True):
        yield


WHICH = "One: The Stone Horse. Two: A Horse for Hire. Or three: Tinkle the Pony. Which one?"


@pytest.mark.parametrize(
    ("answers", "questions", "last", "played"),
    [
        (["the second one"], 1, "Playing A Horse for Hire, from B.", "https://pod/hire.mp3"),
        (["tinkle"], 1, "Playing Tinkle the Pony, from B.", "https://pod/tinkle.mp3"),
        (["something else", "yes"], 2, "Playing The Farm, from B.", "https://pod/farm.mp3"),
        (["banana", "one"], 2, "Playing The Stone Horse, from B.", "https://pod/stone.mp3"),
        (["no"], 1, "Okay.", None),
        (["banana", "no"], 2, "Okay.", None),
        (
            ["something else", "something else"],
            2,
            "That was all I have about horses. Say, tell me a story, for a different one.",
            None,
        ),
        (["banana"] * 4, 4, "Ask me again when you know which story you want.", None),
    ],
)
async def test_which_story(hass, horses, house, answers, questions, last, played):
    house.answers.extend(answers)
    assert await house.say("tell me a story about horses") == ""
    assert house.said[0] == f"I have stories about horses. {WHICH}"
    assert (len(house.said), house.said[-1]) == (questions + 1, last)
    assert house.speaker.played == ([played] if played else [])
    # Only what was played counts as told.
    assert len(house.entry.runtime_data.book.played) == (1 if played else 0)


async def test_nobody_says_which_story(hass, horses, house):
    house.answers.append(None)
    await house.say("tell me a story about horses")
    assert len(house.said) == 1 and not house.speaker.played


async def test_told_stories_come_last(hass, horses, house):
    house.answers.extend(["one", "one"])
    await house.say("tell me a story about horses")
    await house.wait(890)
    house.speaker.set("idle")
    house.said.clear()
    await house.say("tell me a story about ponies")
    assert "One: Tinkle the Pony. Two: A Horse for Hire." in house.said[0]
    assert "Stone Horse" not in house.said[0]


async def test_a_story_that_is_named_is_told_at_once(hass, horses, house):
    assert await house.say("tell me a story about the stone horse") == "Playing The Stone Horse, from B."
    assert not house.said


async def test_an_automation_gets_no_question(hass, horses, house):
    await hass.services.async_call(
        "bedtime_stories", "tell_story", {"satellite": SATELLITE, "topic": "horses"}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.speaker.played == ["https://pod/stone.mp3"]


async def test_a_satellite_that_cannot_ask_which(hass, horses, house):
    hass.states.async_set(SATELLITE, "idle", {"supported_features": 1})
    assert await house.say("tell me a story about horses") == "Playing The Stone Horse, from B."


async def test_a_named_story_also_when_it_was_told(hass, horses, feeds, house):
    house.entry.runtime_data.book.played.append("B/ahorseforhire/1/1")
    assert await house.say("tell me a story about a horse for hire") == "Playing A Horse for Hire, from B."


async def test_refusing_them_all_starts_nothing(hass, horses, house):
    house.answers.extend(["I don't like any of them", None])
    await house.say("tell me a story about horses")
    assert house.said[1].startswith("Then maybe one of these. One: The Farm.") and not house.speaker.played


async def test_the_feeds_are_read_once(hass, house, feeds):
    teller, reads = house.entry.runtime_data, []
    teller.book.stories = {}

    async def refresh():
        reads.append(1)

    with patch.object(teller, "async_refresh", refresh):
        assert "can't get to the stories" in await house.say("tell me a story about horses")
    assert len(reads) == 1
