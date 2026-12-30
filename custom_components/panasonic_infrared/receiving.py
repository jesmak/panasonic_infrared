"""Receiving a press of the remote from an infrared receiver."""

from __future__ import annotations

import asyncio

from homeassistant.components.infrared import InfraredReceivedSignal, async_subscribe_receiver
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .protocol import HEADER, decode

TIMEOUT = 30
# Anything shorter is noise, or another remote's message.
MIN_TIMINGS = 60


class ReceiverUnavailable(HomeAssistantError):
    """The receiver is unavailable, so nothing can come."""


async def async_receive(hass: HomeAssistant, source: str) -> list[int]:
    """Wait for a press and return its pulses and gaps. Raises TimeoutError or ReceiverUnavailable when nothing comes."""
    state = hass.states.get(source)
    if state is None or state.state == STATE_UNAVAILABLE:
        raise ReceiverUnavailable(f"{source} is unavailable")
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
