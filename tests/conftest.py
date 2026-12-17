"""Shared fixtures: an infrared emitter that keeps what it is told to send, and a heat pump that uses it."""

from __future__ import annotations

import pytest
from homeassistant.components.infrared import DOMAIN as INFRARED_DOMAIN
from homeassistant.components.infrared import InfraredCommand, InfraredEmitterEntity
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.panasonic_infrared.const import CONF_EMITTER, CONF_FORMAT, CONF_TEMPERATURE_SENSOR, DOMAIN

EMITTER = "infrared.bedroom_emitter"
SENSOR = "sensor.bedroom_temperature"


class Emitter(InfraredEmitterEntity):
    """Keeps the messages as hex, or fails."""

    entity_id = EMITTER
    _attr_unique_id = "bedroom_emitter"

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.error: Exception | None = None

    async def async_send_command(self, command: InfraredCommand) -> None:
        if self.error:
            raise self.error
        self.sent.append(command.message.hex())


@pytest.fixture
async def emitter(hass: HomeAssistant) -> Emitter:
    assert await async_setup_component(hass, INFRARED_DOMAIN, {})
    entity = Emitter()
    await hass.data[INFRARED_DOMAIN].async_add_entities([entity])
    return entity


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Panasonic",
        entry_id="pump",
        data={CONF_EMITTER: EMITTER, CONF_FORMAT: "eke", CONF_TEMPERATURE_SENSOR: SENSOR},
    )
    entry.add_to_hass(hass)
    return entry
