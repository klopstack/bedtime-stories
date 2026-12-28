"""The settings."""

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from custom_components.bedtime_stories.const import DOMAIN, SUGGESTED_SHOWS


@pytest.fixture(autouse=True)
async def no_setup(hass, monkeypatch):
    """Only the forms, except where the entry is loaded on purpose."""

    async def ready(*_):
        return True

    monkeypatch.setattr("custom_components.bedtime_stories.async_setup_entry", ready)
    assert await async_setup_component(hass, "homeassistant", {})


async def test_add_it(hass):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    chosen = {"shows": ["Circle Round", "Storynory"], "shortest_minutes": 30, "longest_minutes": 20}
    got = await hass.config_entries.flow.async_configure(flow["flow_id"], chosen)
    assert got["errors"] == {"base": "lengths"}
    got = await hass.config_entries.flow.async_configure(flow["flow_id"], chosen | {"shortest_minutes": 5})
    assert got["type"] is FlowResultType.CREATE_ENTRY
    entry = got["result"]
    assert entry.options == {"shortest_minutes": 5, "longest_minutes": 20}
    assert {s.title: s.data["feed"] for s in entry.subentries.values()} == {
        name: SUGGESTED_SHOWS[name] for name in chosen["shows"]
    }
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert again["reason"] == "single_instance_allowed"


async def test_change_the_lengths(hass, entry):
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    got = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"shortest_minutes": 5, "longest_minutes": 5}
    )
    assert got["errors"] == {"base": "lengths"}
    await hass.config_entries.options.async_configure(flow["flow_id"], {"shortest_minutes": 5, "longest_minutes": 40})
    assert entry.options["longest_minutes"] == 40


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        ({"name": "a", "feed": "https://new"}, {"name": "name_taken"}),
        ({"name": "New", "feed": "https://a"}, {"feed": "feed_taken"}),
        ({"name": "New", "feed": "file:///etc/passwd"}, {"feed": "address"}),
        ({"name": "New", "feed": "https://empty"}, {"feed": "cannot_read"}),
        ({"name": "New", "feed": "https://new", "longest_minutes": 3}, {"base": "lengths"}),
    ],
)
async def test_add_a_show(hass, entry, feeds, data, errors):
    feeds["https://new"] = feeds["https://a"]
    where = (entry.entry_id, "show")
    flow = await hass.config_entries.subentries.async_init(where, context={"source": SOURCE_USER})
    got = await hass.config_entries.subentries.async_configure(flow["flow_id"], data)
    assert got["errors"] == errors
    good = {"name": " New  one ", "feed": " https://new", "longest_minutes": 35}
    got = await hass.config_entries.subentries.async_configure(flow["flow_id"], good)
    assert got["type"] is FlowResultType.CREATE_ENTRY
    show = list(entry.subentries.values())[-1]
    assert (show.title, dict(show.data)) == ("New one", {"feed": "https://new", "longest_minutes": 35})


async def test_change_a_show(hass, entry):
    old = next(iter(entry.subentries.values()))
    flow = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "show"), context={"source": SOURCE_RECONFIGURE, "subentry_id": old.subentry_id}
    )
    got = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"name": "A", "feed": "https://a", "longest_minutes": 50}
    )
    assert got["reason"] == "reconfigure_successful"
    assert dict(entry.subentries[old.subentry_id].data) == {"feed": "https://a", "longest_minutes": 50}
