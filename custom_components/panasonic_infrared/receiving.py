"""Receiving a press of the remote, from an infrared receiver or with a Broadlink remote.

Home Assistant has no infrared receiver for a Broadlink remote, which only learns a command and stores it. The code is
read from that storage and then removed from it.
"""

from __future__ import annotations

import asyncio
from base64 import b64decode

from homeassistant.components.infrared import InfraredReceivedSignal, async_get_receivers, async_subscribe_receiver
from homeassistant.components.remote import ATTR_DEVICE, SERVICE_DELETE_COMMAND, SERVICE_LEARN_COMMAND
from homeassistant.components.remote import DOMAIN as REMOTE_DOMAIN
from homeassistant.const import ATTR_COMMAND, ATTR_ENTITY_ID, STATE_OFF, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .protocol import HEADER, decode

TIMEOUT = 30
# Anything shorter is noise, or another remote's message.
MIN_TIMINGS = 60

BROADLINK = "broadlink"
BROADLINK_STORAGE_VERSION = 1
BROADLINK_INFRARED = 0x26
BROADLINK_TICK = 32.84
# Home Assistant shows this in a notification of its own as the button to press.
BROADLINK_COMMAND = "Panasonic remote"


class ReceiverUnavailable(HomeAssistantError):
    """The receiver is turned off or unavailable, so nothing can come."""


@callback
def async_get_sources(hass: HomeAssistant) -> list[str]:
    """The entities a remote can be taught with."""
    remotes = (entry.entity_id for entry in er.async_get(hass).entities.values() if _is_broadlink(entry) and not entry.disabled)
    return [*async_get_receivers(hass), *remotes]


def _is_broadlink(entry: er.RegistryEntry) -> bool:
    return entry.platform == BROADLINK and entry.domain == REMOTE_DOMAIN


async def async_receive(hass: HomeAssistant, source: str) -> list[int]:
    """Wait for a press and return its pulses and gaps. Raises TimeoutError or HomeAssistantError when nothing comes."""
    state = hass.states.get(source)
    if state is None or state.state in (STATE_OFF, STATE_UNAVAILABLE):
        raise ReceiverUnavailable(f"{source} is turned off or unavailable")
    entry = er.async_get(hass).async_get(source)
    if entry and _is_broadlink(entry):
        return await _receive_broadlink(hass, entry)
    received: asyncio.Future[list[int]] = hass.loop.create_future()

    @callback
    def signal(signal: InfraredReceivedSignal) -> None:
        # A receiver may split a message at the gap after its header, and the message itself then comes next.
        if len(signal.timings) >= MIN_TIMINGS and decode(signal.timings) != [HEADER] and not received.done():
            received.set_result(signal.timings)

    unsubscribe = async_subscribe_receiver(hass, source, signal)
    try:
        async with asyncio.timeout(TIMEOUT):
            return await received
    finally:
        unsubscribe()


async def _receive_broadlink(hass: HomeAssistant, entry: er.RegistryEntry) -> list[int]:
    command = {ATTR_ENTITY_ID: entry.entity_id, ATTR_DEVICE: DOMAIN, ATTR_COMMAND: [BROADLINK_COMMAND]}
    await hass.services.async_call(REMOTE_DOMAIN, SERVICE_LEARN_COMMAND, command, blocking=True)
    stored = await Store(hass, BROADLINK_STORAGE_VERSION, f"broadlink_remote_{entry.unique_id}_codes").async_load()
    await hass.services.async_call(REMOTE_DOMAIN, SERVICE_DELETE_COMMAND, command, blocking=True)
    return broadlink_timings(b64decode(stored[DOMAIN][BROADLINK_COMMAND]))


def broadlink_timings(packet: bytes) -> list[int]:
    """The pulses and gaps in a Broadlink packet, in microseconds. Empty when it isn't infrared."""
    if packet[0] != BROADLINK_INFRARED:
        return []
    data = iter(packet[4 : 4 + int.from_bytes(packet[2:4], "little")])
    # A length over a byte is written as a zero and two bytes.
    ticks = [tick or next(data, 0) << 8 | next(data, 0) for tick in data]
    return [round(tick * BROADLINK_TICK) * (-1 if index % 2 else 1) for index, tick in enumerate(ticks)]
