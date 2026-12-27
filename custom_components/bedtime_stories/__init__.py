"""Bedtime Stories: real ones, from podcasts, by voice."""

from __future__ import annotations

import probatio
from homeassistant.components.assist_satellite import DOMAIN as SATELLITE_DOMAIN
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .book import NOBODY
from .const import DOMAIN
from .storyteller import BedtimeStoriesConfigEntry, Storyteller, async_forget

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

TELL_SCHEMA = probatio.Schema(
    {
        probatio.Required("satellite"): cv.entity_domain(SATELLITE_DOMAIN),
        probatio.Optional("topic", default=""): cv.string,
        probatio.Optional("how"): probatio.In(["new", "next", "continue"]),
        probatio.Optional("person"): cv.entity_domain("person"),
    }
)


def _teller(hass: HomeAssistant) -> Storyteller:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
    return entries[0].runtime_data


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the actions."""

    async def tell(call: ServiceCall) -> ServiceResponse:
        data = call.data
        message = await _teller(hass).async_tell(
            data["satellite"], data.get("person", NOBODY), data.get("how"), data["topic"], call.context, speak=True
        )
        return {"message": message}

    async def refresh(call: ServiceCall) -> ServiceResponse:
        return {"stories": dict(await _teller(hass).async_refresh())}

    hass.services.async_register(
        DOMAIN, "tell_story", tell, schema=TELL_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, "refresh", refresh, schema=probatio.Schema({}), supports_response=SupportsResponse.OPTIONAL
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: BedtimeStoriesConfigEntry) -> bool:
    """Start."""
    entry.runtime_data = Storyteller(hass, entry)
    await entry.runtime_data.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: BedtimeStoriesConfigEntry) -> None:
    """The lengths or the shows were changed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: BedtimeStoriesConfigEntry) -> bool:
    """Stop."""
    await entry.runtime_data.async_stop()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: BedtimeStoriesConfigEntry) -> None:
    """Leave nothing behind."""
    await async_forget(hass)
