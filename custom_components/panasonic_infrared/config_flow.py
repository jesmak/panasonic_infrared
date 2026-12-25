"""Adding a heat pump and changing its settings. Its message format is recognised, chosen by series or taught."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.components.infrared import DOMAIN as INFRARED_DOMAIN
from homeassistant.components.infrared import async_get_emitters
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigFlow, ConfigFlowResult
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import CONF_EMITTER, CONF_FORMAT, CONF_TAUGHT, CONF_TEMPERATURE_SENSOR, DOMAIN, TAUGHT
from .protocol import FORMATS
from .receiving import ReceiverUnavailable, async_get_sources, async_receive
from .teaching import POWERFUL, QUIET, SIDEWAYS, START, TOGGLES, Recognising, Teaching, report

_LOGGER = logging.getLogger(__name__)

CONF_SOURCE = "source"
CONF_NEXT = "next"
RETRY = "retry"
SKIP = "skip"
TEACH = "teach"
STOP = "stop"

SHARE_URL = "https://github.com/jesmak/panasonic_infrared/issues/new?template=heat_pump.yml"


class PanasonicInfraredConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds a heat pump, or changes one."""

    VERSION = 1

    _settings: dict[str, Any]
    _source: str | None = None
    _presses: Recognising | Teaching
    _receiving: asyncio.Task[list[int]] | None = None
    _problem: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Add a heat pump."""
        return await self._async_settings("user", {}, user_input)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change a heat pump's settings."""
        return await self._async_settings("reconfigure", self._get_reconfigure_entry().data, user_input)

    async def _async_settings(self, step_id: str, current: Mapping[str, Any], user_input: dict[str, Any] | None) -> ConfigFlowResult:
        emitters = async_get_emitters(self.hass)
        if not emitters:
            return self.async_abort(reason="no_emitters")
        errors: dict[str, str] = {}
        if user_input is not None:
            others = (entry for entry in self._async_current_entries() if entry.entry_id != self.context.get("entry_id"))
            if any(entry.data[CONF_EMITTER] == user_input[CONF_EMITTER] for entry in others):
                errors[CONF_EMITTER] = "already_configured"
            else:
                # A taught format is kept, so that it can be chosen again after trying another.
                self._settings = {key: current[key] for key in (CONF_FORMAT, CONF_TAUGHT) if key in current} | user_input
                return await self.async_step_format()
        values = user_input or current
        schema = vol.Schema(
            {
                vol.Required(CONF_EMITTER, default=values.get(CONF_EMITTER, vol.UNDEFINED)): EntitySelector(
                    EntitySelectorConfig(domain=INFRARED_DOMAIN, include_entities=emitters)
                ),
                # A suggested value rather than a default, so that the field can be emptied.
                vol.Optional(CONF_TEMPERATURE_SENSOR, description={"suggested_value": values.get(CONF_TEMPERATURE_SENSOR)}): EntitySelector(
                    EntitySelectorConfig(domain=SENSOR_DOMAIN, device_class=SensorDeviceClass.TEMPERATURE)
                ),
            }
        )
        return self.async_show_form(step_id=step_id, data_schema=schema, errors=errors)

    async def async_step_format(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask how to find the message format."""
        chosen = CONF_FORMAT in self._settings
        receives = bool(async_get_sources(self.hass))
        options = {"keep": chosen, "recognise": receives, "series": True, "teach": receives, "share": chosen}
        return self.async_show_menu(step_id="format", menu_options=[option for option, shown in options.items() if shown])

    async def async_step_keep(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Keep the format there is."""
        return self._async_finish()

    async def async_step_series(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the format by the heat pump's series."""
        if user_input is not None:
            self._settings |= user_input
            return self._async_finish()
        options = [*FORMATS, *([TAUGHT] if CONF_TAUGHT in self._settings else [])]
        schema = vol.Schema(
            {
                vol.Required(CONF_FORMAT, default=self._settings.get(CONF_FORMAT, vol.UNDEFINED)): SelectSelector(
                    SelectSelectorConfig(options=options, translation_key=CONF_FORMAT, mode=SelectSelectorMode.DROPDOWN)
                )
            }
        )
        return self.async_show_form(step_id="series", data_schema=schema)

    async def async_step_share(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show what to tell about a heat pump that works."""
        if user_input is not None:
            return self._async_finish()
        chosen = self._settings[CONF_FORMAT]
        return self._async_show_report("share", chosen, self._settings[CONF_TAUGHT]["messages"] if chosen == TAUGHT else [])

    async def async_step_recognise(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask what to receive one press with."""
        if user_input is not None:
            self._source = user_input[CONF_SOURCE]
            self._presses = Recognising()
            return await self.async_step_press()
        return self.async_show_form(step_id="recognise", data_schema=vol.Schema(self._source_field()))

    async def async_step_teach(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask what the remote has, and what to receive it with."""
        if user_input is not None:
            self._source = user_input[CONF_SOURCE]
            self._presses = Teaching(user_input[SIDEWAYS], user_input[POWERFUL], user_input[QUIET])
            return await self.async_step_press()
        has = {vol.Required(name, default=True): BooleanSelector() for name in (SIDEWAYS, POWERFUL, QUIET)}
        return self.async_show_form(step_id="teach", data_schema=vol.Schema(self._source_field() | has))

    def _source_field(self) -> dict[vol.Marker, Any]:
        sources = async_get_sources(self.hass)
        selector = EntitySelector(EntitySelectorConfig(include_entities=sources))
        return {vol.Required(CONF_SOURCE, default=self._source or sources[0]): selector}

    async def async_step_press(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Wait for the presses one after another."""
        if self._receiving and self._receiving.done():
            receiving, self._receiving = self._receiving, None
            try:
                self._problem = self._presses.take(receiving.result())
            except TimeoutError:
                self._problem = "nothing_received"
            except ReceiverUnavailable:
                self._problem = "receiver_unavailable"
            except HomeAssistantError as err:
                _LOGGER.warning("Receiving from %s failed: %s", self._source, err)
                self._problem = "nothing_received"
            if self._problem:
                return self.async_show_progress_done(next_step_id="problem")
        press = self._presses.press
        if press is None:
            return self.async_show_progress_done(next_step_id="recognised" if isinstance(self._presses, Recognising) else "taught")
        if self._receiving is None:
            self._receiving = self.hass.async_create_background_task(async_receive(self.hass, self._source), f"{DOMAIN} receiving")
        return self.async_show_progress(
            step_id="press",
            progress_action=press,
            description_placeholders={"number": str(self._presses.number), "count": str(len(self._presses.presses))},
            progress_task=self._receiving,
        )

    async def async_step_problem(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Tell what went wrong with a press, and ask what to do."""
        if user_input is not None:
            if user_input[CONF_NEXT] == STOP:
                return self.async_abort(reason="not_found", description_placeholders=self._report("unknown", self._presses.messages))
            if user_input[CONF_NEXT] == TEACH:
                return await self.async_step_teach()
            if user_input[CONF_NEXT] == SKIP:
                self._presses.skip()
            return await self.async_step_press()
        options = [RETRY, STOP]
        # A timer is found only after the start's press has changed the temperature, so it has to be set again.
        wrong_start = self._problem == "wrong_start" or (self._problem == "timer_on" and self._presses.press == START)
        if self._problem == "unknown_format":
            options.insert(0, TEACH)
        elif wrong_start:
            # Back to what the remote has, as a wrong choice there fails every start.
            options.insert(1, TEACH)
        elif self._presses.press in TOGGLES:
            options.insert(1, SKIP)
        schema = vol.Schema(
            {
                vol.Required(CONF_NEXT, default=options[0]): SelectSelector(
                    SelectSelectorConfig(options=options, translation_key=CONF_NEXT, mode=SelectSelectorMode.LIST)
                )
            }
        )
        # This one's instructions are in a description, as Home Assistant shows Markdown there but not in an error.
        step_id = "wrong_start" if wrong_start else "problem"
        return self.async_show_form(step_id=step_id, data_schema=schema, errors={"base": self._problem or ""})

    async_step_wrong_start = async_step_problem

    async def async_step_recognised(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Tell which format it was, and finish."""
        message_format = self._presses.message_format
        if user_input is not None:
            self._settings[CONF_FORMAT] = message_format
            return self._async_finish()
        return self.async_show_form(
            step_id="recognised", data_schema=vol.Schema({}), description_placeholders={"format": message_format.upper()}
        )

    async def async_step_taught(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show what was received, for sharing, and finish."""
        if user_input is not None:
            self._settings |= {CONF_FORMAT: TAUGHT, CONF_TAUGHT: self._presses.result()}
            return self._async_finish()
        return self._async_show_report("taught", TAUGHT, self._presses.messages)

    def _async_show_report(self, step_id: str, message_format: str, messages: list[str]) -> ConfigFlowResult:
        return self.async_show_form(
            step_id=step_id, data_schema=vol.Schema({}), description_placeholders=self._report(message_format, messages)
        )

    def _report(self, message_format: str, messages: list[str]) -> dict[str, str]:
        return {"report": report(message_format, messages), "url": SHARE_URL}

    def _async_finish(self) -> ConfigFlowResult:
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data=self._settings)
        return self.async_create_entry(
            title="Panasonic", data=self._settings, description="added", description_placeholders={"url": SHARE_URL}
        )
