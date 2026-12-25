"""Adding a heat pump, changing its settings and teaching its format."""

from __future__ import annotations

import asyncio
from base64 import b64encode
from typing import Any

import pytest
from homeassistant.components.infrared import DOMAIN as INFRARED_DOMAIN
from homeassistant.components.infrared import InfraredReceivedSignal, InfraredReceiverEntity
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.panasonic_infrared.const import (
    CONF_EMITTER,
    CONF_FORMAT,
    CONF_TAUGHT,
    DOMAIN,
    TAUGHT,
)
from custom_components.panasonic_infrared.diagnostics import async_get_config_entry_diagnostics
from custom_components.panasonic_infrared.protocol import HEADER, POWERFUL, PanasonicCommand
from custom_components.panasonic_infrared.receiving import BROADLINK_TICK, ReceiverUnavailable, async_receive

from .conftest import EMITTER, SENSOR, Emitter
from .test_teaching import PRESSES, UNKNOWN, timings, with_timer

RECEIVER = "infrared.bedroom_receiver"
SETTINGS = {CONF_EMITTER: EMITTER}
REMOTE = {"source": RECEIVER, "sideways": True, "powerful": True, "quiet": True}


class Receiver(InfraredReceiverEntity):
    """Receives what it is told to."""

    entity_id = RECEIVER
    _attr_unique_id = "bedroom_receiver"

    def receive(self, received: list[int]) -> None:
        self._handle_received_signal(InfraredReceivedSignal(timings=received))


@pytest.fixture
async def receiver(hass: HomeAssistant, emitter: Emitter) -> Receiver:
    entity = Receiver()
    await hass.data[INFRARED_DOMAIN].async_add_entities([entity])
    return entity


async def configure(hass: HomeAssistant, result: dict[str, Any], *answers: dict[str, Any] | str) -> dict[str, Any]:
    """Answer the steps one after another, a menu with its option's name."""
    for answer in answers:
        step = {"next_step_id": answer} if isinstance(answer, str) else answer
        result = await hass.config_entries.flow.async_configure(result["flow_id"], step)
    return result


async def start(hass: HomeAssistant, *answers: dict[str, Any] | str) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    return await configure(hass, result, *answers)


async def receive(hass: HomeAssistant, receiver: Receiver, result: dict[str, Any], *messages: str) -> dict[str, Any]:
    """Receive the presses, and continue to the step after them."""
    for message in messages:
        await settle(hass)
        # The header alone first, as a receiver that splits the message gives it.
        header = PanasonicCommand(HEADER).get_raw_timings()
        receiver.receive(header[: len(header) // 2])
        receiver.receive(timings(message))
    await settle(hass)
    return await hass.config_entries.flow.async_configure(result["flow_id"])


async def reconfigure(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id})


async def settle(hass: HomeAssistant) -> None:
    """Let the listening start or end, which is a background task that isn't waited for otherwise."""
    for _ in range(10):
        await asyncio.sleep(0)
    await hass.async_block_till_done()


async def test_adds_a_heat_pump_by_its_series(hass: HomeAssistant, emitter: Emitter) -> None:
    result = await start(hass, SETTINGS)
    # Nothing can receive, so the remote can't be used.
    assert result["menu_options"] == ["series"]
    result = await configure(hass, result, "series", {CONF_FORMAT: "nke"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {**SETTINGS, CONF_FORMAT: "nke"}
    assert "swing_horizontal_modes" not in hass.states.get("climate.panasonic").attributes


async def test_adds_a_heat_pump_by_one_press(hass: HomeAssistant, receiver: Receiver) -> None:
    result = await start(hass, SETTINGS)
    assert result["menu_options"] == ["recognise", "series", "teach"]
    result = await configure(hass, result, "recognise", {"source": RECEIVER})
    assert (result["type"], result["progress_action"]) == (FlowResultType.SHOW_PROGRESS, "recognise")
    result = await receive(hass, receiver, result, PRESSES[3])
    assert (result["step_id"], result["description_placeholders"]) == ("recognised", {"format": "EKE"})
    result = await configure(hass, result, {})
    await hass.async_block_till_done()
    assert result["data"] == {**SETTINGS, CONF_FORMAT: "eke"}


async def test_an_unknown_format_leads_to_teaching(hass: HomeAssistant, receiver: Receiver) -> None:
    result = await start(hass, SETTINGS, "recognise", {"source": RECEIVER})
    result = await receive(hass, receiver, result, UNKNOWN)
    assert (result["step_id"], result["errors"]) == ("problem", {"base": "unknown_format"})
    result = await configure(hass, result, {"next": "teach"}, REMOTE)
    assert result["progress_action"] == "start"


async def test_needs_an_emitter(hass: HomeAssistant) -> None:
    result = await start(hass)
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "no_emitters")


async def test_an_emitter_controls_one_heat_pump(hass: HomeAssistant, emitter: Emitter, entry: MockConfigEntry) -> None:
    result = await start(hass, SETTINGS)
    assert result["errors"] == {CONF_EMITTER: "already_configured"}

    other = MockConfigEntry(domain=DOMAIN, data={CONF_EMITTER: "infrared.other", CONF_FORMAT: "eke"})
    other.add_to_hass(hass)
    result = await configure(hass, await reconfigure(hass, other), SETTINGS)
    assert result["errors"] == {CONF_EMITTER: "already_configured"}


async def test_the_sensor_can_be_removed(hass: HomeAssistant, emitter: Emitter, entry: MockConfigEntry) -> None:
    hass.states.async_set(SENSOR, "18", {"unit_of_measurement": "°C"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = await configure(hass, await reconfigure(hass, entry), SETTINGS, "keep")
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**SETTINGS, CONF_FORMAT: "eke"}
    assert hass.states.get("climate.panasonic").attributes["current_temperature"] is None


async def test_teaches_the_format(hass: HomeAssistant, receiver: Receiver, emitter: Emitter) -> None:
    result = await start(hass, SETTINGS, "teach", REMOTE)
    result = await receive(hass, receiver, result, *PRESSES)
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "taught")
    report = result["description_placeholders"]["report"]
    assert PRESSES[-1] in report
    result = await configure(hass, result, {})
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.data[CONF_FORMAT] == TAUGHT

    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": "climate.panasonic", "temperature": 20, "hvac_mode": "heat"}, blocking=True
    )
    assert emitter.sent == [PRESSES[0]]

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert len(diagnostics[CONF_TAUGHT]["messages"]) == 9
    assert EMITTER not in str(diagnostics)

    # The same text can be found again after trying the heat pump.
    result = await configure(hass, await reconfigure(hass, entry), SETTINGS, "share")
    assert result["description_placeholders"]["report"] == report

    # Another format can be tried without losing the taught one.
    await configure(hass, await reconfigure(hass, entry), SETTINGS, "series", {CONF_FORMAT: "pke"})
    await hass.async_block_till_done()
    assert entry.data[CONF_FORMAT] == "pke"
    await configure(hass, await reconfigure(hass, entry), SETTINGS, "series", {CONF_FORMAT: TAUGHT})
    await hass.async_block_till_done()
    assert (entry.data[CONF_FORMAT], len(entry.data[CONF_TAUGHT]["messages"])) == (TAUGHT, 9)


async def test_teaching_can_be_retried_and_stopped(hass: HomeAssistant, receiver: Receiver, monkeypatch: pytest.MonkeyPatch) -> None:
    result = await start(hass, SETTINGS, "teach", REMOTE)
    result = await receive(hass, receiver, result, PRESSES[1])
    assert (result["step_id"], result["errors"]) == ("wrong_start", {"base": "wrong_start"})

    monkeypatch.setattr("custom_components.panasonic_infrared.receiving.TIMEOUT", 0)
    result = await configure(hass, result, {"next": "retry"})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    result = await receive(hass, receiver, result)
    assert result["errors"] == {"base": "nothing_received"}

    result = await configure(hass, result, {"next": "stop"})
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "not_found")
    assert PRESSES[1] in result["description_placeholders"]["report"]


async def test_the_choices_can_be_changed_after_a_wrong_start(hass: HomeAssistant, receiver: Receiver) -> None:
    result = await start(hass, SETTINGS, "teach", REMOTE)
    result = await receive(hass, receiver, result, PRESSES[1])
    result = await configure(hass, result, {"next": "teach"})
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "teach")


async def test_a_timer_on_the_remote_is_told_about(hass: HomeAssistant, receiver: Receiver) -> None:
    result = await start(hass, SETTINGS, "recognise", {"source": RECEIVER})
    result = await receive(hass, receiver, result, with_timer(PRESSES[0]))
    assert (result["step_id"], result["errors"]) == ("problem", {"base": "timer_on"})

    # The first press of teaching has changed the temperature, so the start is asked for again.
    result = await start(hass, SETTINGS, "teach", REMOTE)
    result = await receive(hass, receiver, result, with_timer(PRESSES[0]))
    assert (result["step_id"], result["errors"]) == ("wrong_start", {"base": "timer_on"})


async def test_an_unavailable_receiver_is_told_about(hass: HomeAssistant, receiver: Receiver) -> None:
    hass.states.async_set(RECEIVER, STATE_UNAVAILABLE)
    result = await start(hass, SETTINGS, "recognise", {"source": RECEIVER})
    result = await receive(hass, receiver, result)
    assert result["errors"] == {"base": "receiver_unavailable"}


async def test_a_button_the_new_format_lacks_is_removed(hass: HomeAssistant, emitter: Emitter, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    registry = er.async_get(hass)
    assert registry.async_get("button.panasonic_quiet")
    taught = {
        "template": "0220e004000800800000000ee00000810006",
        "sideways": True,
        "powerful": POWERFUL.hex(),
        "quiet": None,
        "messages": [],
    }
    hass.config_entries.async_update_entry(entry, data={**SETTINGS, CONF_FORMAT: TAUGHT, CONF_TAUGHT: taught})
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert registry.async_get("button.panasonic_powerful")
    assert registry.async_get("button.panasonic_quiet") is None


async def test_closing_the_dialog_stops_receiving_and_saves_nothing(
    hass: HomeAssistant, receiver: Receiver, monkeypatch: pytest.MonkeyPatch
) -> None:
    ended: list[str] = []

    async def wait(hass: HomeAssistant, source: str) -> list[int]:
        try:
            return await async_receive(hass, source)
        finally:
            ended.append(source)

    monkeypatch.setattr("custom_components.panasonic_infrared.config_flow.async_receive", wait)
    result = await start(hass, SETTINGS, "teach", REMOTE)
    await settle(hass)
    assert ended == []
    hass.config_entries.flow.async_abort(result["flow_id"])
    await settle(hass)
    assert ended == [RECEIVER]
    assert hass.config_entries.async_entries(DOMAIN) == []


async def test_receives_with_a_broadlink_remote(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    sent = timings(PRESSES[0])
    data = bytearray()
    for timing in sent:
        ticks = round(abs(timing) / BROADLINK_TICK)
        data += bytes([ticks]) if ticks < 256 else bytes([0, *ticks.to_bytes(2, "big")])
    packet = bytes([0x26, 0, *len(data).to_bytes(2, "little"), *data, 0, 0])
    er.async_get(hass).async_get_or_create("remote", "broadlink", "aabbccddeeff", suggested_object_id="living_room")
    hass.states.async_set("remote.living_room", STATE_ON)

    async def learn(call: ServiceCall) -> None:
        # Home Assistant tells to press the button by this name, so it can't be one of the integration's own.
        assert call.data["command"] == ["Panasonic remote"]
        codes = {call.data["device"]: {call.data["command"][0]: b64encode(packet).decode()}}
        hass_storage["broadlink_remote_aabbccddeeff_codes"] = {"version": 1, "data": codes}

    deleted: list[str] = []

    async def delete(call: ServiceCall) -> None:
        deleted.extend(call.data["command"])

    hass.services.async_register("remote", "learn_command", learn)
    hass.services.async_register("remote", "delete_command", delete)

    received = await async_receive(hass, "remote.living_room")
    assert all(abs(a - b) <= BROADLINK_TICK for a, b in zip(received, sent, strict=True))
    assert deleted == ["Panasonic remote"]

    # Turned off, it would return at once without learning.
    hass.states.async_set("remote.living_room", STATE_OFF)
    with pytest.raises(ReceiverUnavailable):
        await async_receive(hass, "remote.living_room")
