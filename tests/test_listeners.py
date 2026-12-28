"""Shows for an age."""

from types import MappingProxyType
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigSubentry

from custom_components.bedtime_stories.listeners import Listener

NOT_YET = "I don't have stories for you yet."
WHO = "I can't tell who is talking, and I don't have stories for everybody."


@pytest.mark.parametrize(
    ("listener", "want"),
    [
        (Listener(), [True, False, False]),
        (Listener(8), [True, True, False]),
        (Listener(7.9), [True, False, False]),
        (Listener(0, also={"old"}), [True, False, True]),
        (Listener(99, never={"all"}), [False, True, True]),
        (Listener(99, also={"mid"}, never={"mid"}), [True, False, True]),
    ],
)
def test_may_hear(listener, want):
    assert [listener.may_hear(show, age) for show, age in (("all", 0), ("mid", 8), ("old", 12))] == want


async def rate(hass, entry, **ages):
    """Show A is for this age, and so on."""
    for show in entry.get_subentries_of_type("show"):
        if show.title in ages:
            hass.config_entries.async_update_subentry(
                entry, show, data={"feed": show.data["feed"], "from_age": ages[show.title]}
            )
    await hass.async_block_till_done(wait_background_tasks=True)


async def listen(hass, entry, person, age, also=(), never=()):
    """Add a listener, with shows by name."""
    ids = {show.title: show.subentry_id for show in entry.get_subentries_of_type("show")}
    data = {
        "person": person,
        "age": age,
        "also_shows": [ids[name] for name in also],
        "never_shows": [ids[name] for name in never],
    }
    listener = ConfigSubentry(data=MappingProxyType(data), subentry_type="listener", title=person, unique_id=None)
    hass.config_entries.async_add_subentry(entry, listener)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_by_age(hass, house):
    """The first choice is always The Barn, from A."""
    await rate(hass, house.entry, A=8)
    await listen(hass, house.entry, "person.anna", 8)
    await listen(hass, house.entry, "person.tom", 7)
    for who, want in (
        ("person.anna", "Playing The Barn, part 1, from A."),
        ("person.tom", "Playing The Fox, from B."),
        ("person.guest", "Playing The Fox, from B."),
        (None, "Playing The Fox, from B."),
    ):
        house.who[0] = who
        assert await house.say("tell me a new story") == want
    house.who[0] = "person.tom"
    assert (await house.say("tell me a story about the barn")).startswith("I don't have a story about")


async def test_switched_on_and_off_for_one(hass, house):
    await rate(hass, house.entry, A=8)
    await listen(hass, house.entry, "person.anna", 12, never=["A"])
    await listen(hass, house.entry, "person.tom", 3, also=["A"], never=["B"])
    house.who[0] = "person.anna"
    assert await house.say("tell me a new story") == "Playing The Fox, from B."
    house.who[0] = "person.tom"
    assert await house.say("tell me a new story") == "Playing The Barn, part 1, from A."
    # Another name does not change that.
    show = house.entry.get_subentries_of_type("show")[0]
    hass.config_entries.async_update_subentry(house.entry, show, title="Z")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await house.say("the next part") == "Playing The Barn, part 1, from Z."


async def test_somebody_elses_story_is_not_offered(hass, house):
    await rate(hass, house.entry, A=8)
    await listen(hass, house.entry, "person.anna", 8)
    house.who[0] = "person.anna"
    await house.say("tell me a story")
    await house.wait(400)
    house.speaker.set("idle")
    house.who[0] = None
    assert await house.say("keep going with the story") == "There is no story to go on with. Say, tell me a story."
    assert await house.say("tell me a story") == "Playing The Fox, from B."
    assert house.said == []


async def test_nothing_for_them(hass, house):
    await rate(hass, house.entry, A=8, B=8)
    with patch.object(house.entry.runtime_data, "async_refresh") as refresh:
        assert await house.say("tell me a story") == WHO
    refresh.assert_not_called()
    house.who[0] = "person.tom"
    assert await house.say("tell me a story about the fox") == NOT_YET
    assert house.speaker.played == []
    hass.config_entries.async_update_entry(house.entry, options={**house.entry.options, "others_age": 8})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await house.say("tell me a story") == "Playing The Barn, part 1, from A."


async def test_the_action_too(hass, house):
    await rate(hass, house.entry, A=8, B=8)
    await listen(hass, house.entry, "person.anna", 8)

    async def tell(**data):
        got = await hass.services.async_call(
            "bedtime_stories",
            "tell_story",
            {"satellite": "assist_satellite.bedroom", **data},
            blocking=True,
            return_response=True,
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        return got["message"]

    assert await tell() == WHO
    assert await tell(person="person.anna") == "Playing The Barn, part 1, from A."
