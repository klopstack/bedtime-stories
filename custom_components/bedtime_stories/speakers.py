"""Which speaker a voice satellite plays on, and who talks to it."""

from __future__ import annotations

import logging
import re

from homeassistant.components.assist_satellite import DOMAIN as SATELLITE_DOMAIN
from homeassistant.components.media_player import DOMAIN as PLAYER_DOMAIN
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.const import STATE_OFF, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from .book import NOBODY

_LOGGER = logging.getLogger(__name__)
LABEL = re.compile(r"plays on:\s*(.+)", re.I)


def _plain(name: str | None) -> str:
    return re.sub(r"\s+speakers?$", "", (name or "").strip().lower())


@callback
def async_satellite(hass: HomeAssistant, satellite: str | None, device_id: str | None) -> str | None:
    """The satellite that was talked to."""
    if satellite or not device_id:
        return satellite or None
    entries = er.async_entries_for_device(er.async_get(hass), device_id)
    return next((entry.entity_id for entry in entries if entry.domain == SATELLITE_DOMAIN), None)


@callback
def async_player(hass: HomeAssistant, satellite: str) -> str | None:
    """The media player for this satellite.

    The one in the label "Plays on: NAME" of its device, else the one with the same name as the device, now or before it
    was renamed, else the satellite's own. A Music Assistant player wins over another with the same name, because it can
    go on in the middle.
    """
    entities = er.async_get(hass)
    entry = entities.async_get(satellite)
    device = dr.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    if device is None:
        return None
    labels = lr.async_get(hass)
    names = [label.name for label_id in sorted(device.labels) if (label := labels.async_get_label(label_id))]
    labelled = next((found[1] for name in names if (found := LABEL.match(name))), None)
    wanted = _plain(labelled or device.name_by_user or device.name)

    usable = []
    for state in hass.states.async_all(PLAYER_DOMAIN):
        features = state.attributes.get("supported_features", 0)
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            continue
        if not features & MediaPlayerEntityFeature.PLAY_MEDIA:
            continue
        own = entities.async_get(state.entity_id)
        # Without "repeat" it is a group that is off, or something else than Music Assistant plays on it.
        rank = (
            state.state == STATE_OFF,  # only when there is no other: some players are off whenever they are silent
            not (own and own.platform == "music_assistant"),
            state.attributes.get("repeat") is None,
            state.entity_id,
        )
        usable.append((rank, state, own))
    usable.sort(key=lambda found: found[0])

    def is_own(entity: er.RegistryEntry | None) -> bool:
        return entity is not None and entity.device_id == device.id

    named = [found for found in usable if wanted and _plain(found[1].name) == wanted]
    before = _plain(device.name)
    if not labelled and before and before != wanted and all(is_own(own) for _, _, own in named):
        # The satellite was renamed, and its own player with it. The one in Music Assistant still has the old name.
        old = [found for found in usable if _plain(found[1].name) == before and not is_own(found[2])]
        named = sorted(old + named, key=lambda found: (found[0][0], is_own(found[2]), found[0]))
    if named:
        return named[0][1].entity_id
    if labelled:
        _LOGGER.warning("No media player called %s is available, as the label of %s says", labelled, satellite)
        return None
    return next((state.entity_id for _, state, own in usable if is_own(own)), None)


@callback
def async_autoplay(hass: HomeAssistant, player: str) -> str | None:
    """The switch of Music Assistant for what it does when the queue of this player is over."""
    entities = er.async_get(hass)
    if (own := entities.async_get(player)) is None or own.platform != "music_assistant":
        return None
    return entities.async_get_entity_id("switch", own.platform, f"{own.unique_id}_queue_autoplay")


async def async_who(hass: HomeAssistant, context: Context | None) -> str:
    """The person who talks, as the Speaker ID integration recognized them; else "nobody"."""
    if not hass.services.has_service("speaker_id", "get_speaker"):
        return NOBODY
    try:
        found = await hass.services.async_call(
            "speaker_id", "get_speaker", {}, blocking=True, context=context, return_response=True
        )
    except Exception as err:  # a story does not need to know
        _LOGGER.warning("Could not ask who is talking: %s", err)
        return NOBODY
    person = found.get("person") if found else None
    return person if isinstance(person, str) and person else NOBODY
