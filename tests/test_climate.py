"""What the entities send, and what they show and remember."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components.climate import HVACMode
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_mock_restore_state_shutdown_restart

from custom_components.panasonic_infrared.protocol import FORMATS, POWERFUL, QUIET, AcState, Fan, Horizontal, Mode, Vertical

from .conftest import EMITTER, SENSOR, Emitter

PUMP = "climate.panasonic"
TESTED = FORMATS["eke"]


@pytest.fixture(autouse=True)
async def pump(hass: HomeAssistant, emitter: Emitter, entry: MockConfigEntry) -> None:
    hass.states.async_set(SENSOR, "64.4", {"unit_of_measurement": "°F"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def call(hass: HomeAssistant, action: str, **data: Any) -> State:
    await hass.services.async_call("climate", action, {"entity_id": PUMP, **data}, blocking=True)
    return hass.states.get(PUMP)


async def test_every_change_sends_the_whole_state(hass: HomeAssistant, emitter: Emitter) -> None:
    await call(hass, "set_temperature", temperature=20, hvac_mode=HVACMode.HEAT)
    await call(hass, "set_fan_mode", fan_mode="medium_high")
    await call(hass, "set_swing_mode", swing_mode="lowest")
    state = await call(hass, "set_swing_horizontal_mode", swing_horizontal_mode="far_left")

    expected = {"power": True, "mode": Mode.HEAT, "temperature": 20}
    messages = [AcState(**expected)]
    for change in ({"fan": Fan.MEDIUM_HIGH}, {"vertical": Vertical.LOWEST}, {"horizontal": Horizontal.FAR_LEFT}):
        expected |= change
        messages.append(AcState(**expected))
    assert emitter.sent == [message.message(TESTED).hex() for message in messages]

    assert state.state == HVACMode.HEAT
    assert state.attributes["temperature"] == 20
    assert state.attributes["fan_mode"] == "medium_high"
    assert state.attributes["swing_mode"] == "lowest"
    assert state.attributes["swing_horizontal_mode"] == "far_left"


async def test_changes_while_off_wait_until_it_starts(hass: HomeAssistant, emitter: Emitter) -> None:
    await call(hass, "set_temperature", temperature=18)
    state = await call(hass, "set_fan_mode", fan_mode="low")
    assert emitter.sent == []
    assert (state.state, state.attributes["temperature"]) == (HVACMode.OFF, 18)

    await call(hass, "set_hvac_mode", hvac_mode=HVACMode.DRY)
    assert emitter.sent == [AcState(power=True, mode=Mode.DRY, temperature=18, fan=Fan.LOW).message(TESTED).hex()]


async def test_turns_on_in_the_last_mode(hass: HomeAssistant, emitter: Emitter) -> None:
    await call(hass, "set_hvac_mode", hvac_mode=HVACMode.COOL)
    assert (await call(hass, "turn_off")).state == HVACMode.OFF
    assert (await call(hass, "turn_on")).state == HVACMode.COOL
    assert emitter.sent[1] == AcState(power=False, mode=Mode.COOL).message(TESTED).hex()
    assert emitter.sent[2] == emitter.sent[0]


async def test_turning_off_is_sent_even_when_off(hass: HomeAssistant, emitter: Emitter) -> None:
    await call(hass, "turn_off")
    assert emitter.sent == [AcState(power=False).message(TESTED).hex()]


async def test_a_temperature_can_come_with_off(hass: HomeAssistant, emitter: Emitter) -> None:
    await call(hass, "set_hvac_mode", hvac_mode=HVACMode.HEAT)
    state = await call(hass, "set_temperature", temperature=17, hvac_mode=HVACMode.OFF)
    assert emitter.sent[1:] == [AcState(power=False, mode=Mode.HEAT, temperature=17).message(TESTED).hex()]
    assert (state.state, state.attributes["temperature"]) == (HVACMode.OFF, 17)


async def test_a_mode_the_heat_pump_lacks_is_refused_with_a_temperature_too(hass: HomeAssistant, emitter: Emitter) -> None:
    with pytest.raises(ServiceValidationError, match="heat_cool"):
        await call(hass, "set_temperature", temperature=20, hvac_mode=HVACMode.AUTO)
    assert emitter.sent == []


async def test_a_failed_send_changes_nothing(hass: HomeAssistant, emitter: Emitter) -> None:
    emitter.error = HomeAssistantError("out of reach")
    with pytest.raises(HomeAssistantError):
        await call(hass, "set_hvac_mode", hvac_mode=HVACMode.HEAT)
    assert hass.states.get(PUMP).state == HVACMode.OFF


async def test_remembers_the_state_over_a_restart(
    hass: HomeAssistant, hass_storage: dict[str, Any], emitter: Emitter, entry: MockConfigEntry
) -> None:
    await call(hass, "set_temperature", temperature=17, hvac_mode=HVACMode.HEAT)
    await call(hass, "set_swing_mode", swing_mode="high")
    await call(hass, "turn_off")
    emitter.sent.clear()

    assert await hass.config_entries.async_unload(entry.entry_id)
    # Writes the states to storage and reads them back, so that they go through JSON.
    await async_mock_restore_state_shutdown_restart(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get(PUMP)
    assert (state.state, state.attributes["temperature"], state.attributes["swing_mode"]) == (HVACMode.OFF, 17, "high")
    assert emitter.sent == []
    assert (await call(hass, "turn_on")).state == HVACMode.HEAT


async def test_shows_the_rooms_temperature(hass: HomeAssistant) -> None:
    assert hass.states.get(PUMP).attributes["current_temperature"] == 18
    hass.states.async_set(SENSOR, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert hass.states.get(PUMP).attributes["current_temperature"] is None


async def test_unavailable_with_its_emitter(hass: HomeAssistant) -> None:
    hass.states.async_set(EMITTER, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert hass.states.get(PUMP).state == STATE_UNAVAILABLE


async def test_buttons(hass: HomeAssistant, emitter: Emitter) -> None:
    for button in ("button.panasonic_powerful", "button.panasonic_quiet"):
        await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert emitter.sent == [POWERFUL.hex(), QUIET.hex()]


async def test_renamed_entities_are_followed(hass: HomeAssistant, emitter: Emitter, entry: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    # Out of the way for a moment, as an ID with a state isn't given to a new entity.
    hass.states.async_remove(SENSOR)
    registry.async_get_or_create("sensor", "test", "temperature", suggested_object_id="bedroom_temperature")
    registry.async_update_entity(SENSOR, new_entity_id="sensor.renamed_temperature")
    hass.states.async_set("sensor.renamed_temperature", "21", {"unit_of_measurement": "°C"})
    await hass.async_block_till_done()
    registry.async_update_entity(EMITTER, new_entity_id="infrared.renamed_emitter")
    await hass.async_block_till_done()

    assert hass.states.get(PUMP).attributes["current_temperature"] == 21
    await call(hass, "set_temperature", temperature=20, hvac_mode=HVACMode.HEAT)
    assert len(emitter.sent) == 1
