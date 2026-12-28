"""The settings: the shows, how long a story may be, and who may hear what."""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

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
    CONF_SHOWS,
    DEFAULT_LONGEST,
    DEFAULT_SHORTEST,
    DOMAIN,
    SUBENTRY_LISTENER,
    SUBENTRY_SHOW,
    SUGGESTED_SHOWS,
)
from .storyteller import FeedError, async_fetch

MINUTES = NumberSelector(
    NumberSelectorConfig(min=0, max=240, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="min")
)
AGE = NumberSelector(
    NumberSelectorConfig(min=0, max=99, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="years")
)
LENGTHS = probatio.Schema(
    {
        probatio.Required(CONF_SHORTEST, default=DEFAULT_SHORTEST): MINUTES,
        probatio.Required(CONF_LONGEST, default=DEFAULT_LONGEST): MINUTES,
    }
)
OPTIONS = LENGTHS.extend({probatio.Required(CONF_OTHERS_AGE, default=0): AGE})
SHOW = probatio.Schema(
    {
        probatio.Required(CONF_NAME): TextSelector(),
        probatio.Required(CONF_FEED): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
        probatio.Optional(CONF_RATING): AGE,
        probatio.Optional(CONF_SHORTEST): MINUTES,
        probatio.Optional(CONF_LONGEST): MINUTES,
    }
)


class BedtimeStoriesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add the integration."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which of the suggested shows, and how long."""
        errors = {}
        if user_input is not None:
            if user_input[CONF_SHORTEST] < user_input[CONF_LONGEST]:
                return self.async_create_entry(
                    title="Bedtime Stories",
                    data={},
                    options={key: user_input[key] for key in (CONF_SHORTEST, CONF_LONGEST)},
                    subentries=[
                        ConfigSubentryData(
                            subentry_type=SUBENTRY_SHOW,
                            title=name,
                            unique_id=None,
                            data={CONF_FEED: SUGGESTED_SHOWS[name]},
                        )
                        for name in user_input[CONF_SHOWS]
                    ],
                )
            errors["base"] = "lengths"
        shows = SelectSelector(
            SelectSelectorConfig(options=list(SUGGESTED_SHOWS), multiple=True, mode=SelectSelectorMode.LIST)
        )
        schema = probatio.Schema({probatio.Required(CONF_SHOWS, default=list(SUGGESTED_SHOWS)): shows}).extend(
            LENGTHS.schema
        )
        return self.async_show_form(
            step_id="user", data_schema=self.add_suggested_values_to_schema(schema, user_input), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Change what counts for all shows."""
        return SettingsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        """Shows and listeners are added one by one."""
        return {SUBENTRY_SHOW: ShowFlow, SUBENTRY_LISTENER: ListenerFlow}


class SettingsFlow(OptionsFlow):
    """Change what counts for all shows."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """How long a story may be, and what is for a voice that is not recognized."""
        errors = {}
        if user_input is not None:
            if user_input[CONF_SHORTEST] < user_input[CONF_LONGEST]:
                return self.async_create_entry(data=user_input)
            errors["base"] = "lengths"
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(OPTIONS, user_input or self.config_entry.options),
            errors=errors,
        )


def _others(entry: ConfigEntry, kind: str, old: ConfigSubentry | None) -> list[ConfigSubentry]:
    """All of this kind but the one that is changed."""
    return [s for s in entry.get_subentries_of_type(kind) if old is None or s.subentry_id != old.subentry_id]


class ShowFlow(ConfigSubentryFlow):
    """Add or change a show."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Add one."""
        return await self._async_form("user", user_input, None)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Change one."""
        return await self._async_form("reconfigure", user_input, self._get_reconfigure_subentry())

    async def _async_form(
        self, step: str, user_input: dict[str, Any] | None, old: ConfigSubentry | None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"error": ""}
        if user_input is not None:
            data = dict(user_input)
            name = " ".join(data.pop(CONF_NAME).split())
            feed = data[CONF_FEED] = data[CONF_FEED].strip()
            entry = self._get_entry()
            others = _others(entry, SUBENTRY_SHOW, old)
            shortest = data.get(CONF_SHORTEST, entry.options.get(CONF_SHORTEST, DEFAULT_SHORTEST))
            longest = data.get(CONF_LONGEST, entry.options.get(CONF_LONGEST, DEFAULT_LONGEST))
            if not name or name.lower() in (s.title.lower() for s in others):
                errors[CONF_NAME] = "name_taken"
            elif not feed.startswith(("https://", "http://")):
                errors[CONF_FEED] = "address"
            elif feed in (s.data[CONF_FEED] for s in others):
                errors[CONF_FEED] = "feed_taken"
            elif shortest >= longest:
                errors["base"] = "lengths"
            else:
                try:
                    await async_fetch(self.hass, name, feed)
                except FeedError as err:
                    errors[CONF_FEED] = "cannot_read"
                    placeholders["error"] = str(err)
            if not errors:
                if old is None:
                    return self.async_create_entry(title=name, data=data)
                return self.async_update_and_abort(entry, old, title=name, data=data)
        elif old is not None:
            user_input = {CONF_NAME: old.title, **old.data}
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(SHOW, user_input),
            errors=errors,
            description_placeholders=placeholders,
        )


class ListenerFlow(ConfigSubentryFlow):
    """Add or change a person with an age."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Add one."""
        return self._form("user", user_input, None)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Change one."""
        return self._form("reconfigure", user_input, self._get_reconfigure_subentry())

    @callback
    def _form(self, step: str, user_input: dict[str, Any] | None, old: ConfigSubentry | None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_entry()
        shows = entry.get_subentries_of_type(SUBENTRY_SHOW)
        if user_input is not None:
            person = user_input[CONF_PERSON]
            if person in (s.data[CONF_PERSON] for s in _others(entry, SUBENTRY_LISTENER, old)):
                errors[CONF_PERSON] = "person_taken"
            elif set(user_input.get(CONF_ALSO, ())) & set(user_input.get(CONF_NEVER, ())):
                errors["base"] = "both"
            else:
                state = self.hass.states.get(person)
                title = state.name if state else person
                if old is None:
                    return self.async_create_entry(title=title, data=user_input)
                return self.async_update_and_abort(entry, old, title=title, data=user_input)
        elif old is not None:
            # A show that was removed since is not in the list, and would be refused.
            there = {show.subentry_id for show in shows}
            user_input = dict(old.data) | {
                key: [i for i in old.data.get(key, ()) if i in there] for key in (CONF_ALSO, CONF_NEVER)
            }
        choice = SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(
                        value=show.subentry_id,
                        label=f"{show.title} ({rating:g}+)" if (rating := show.data.get(CONF_RATING)) else show.title,
                    )
                    for show in shows
                ],
                multiple=True,
                mode=SelectSelectorMode.LIST,
            )
        )
        schema = probatio.Schema(
            {
                probatio.Required(CONF_PERSON): EntitySelector(EntitySelectorConfig(domain="person")),
                probatio.Required(CONF_AGE): AGE,
                probatio.Optional(CONF_ALSO, default=[]): choice,
                probatio.Optional(CONF_NEVER, default=[]): choice,
            }
        )
        return self.async_show_form(
            step_id=step, data_schema=self.add_suggested_values_to_schema(schema, user_input), errors=errors
        )
