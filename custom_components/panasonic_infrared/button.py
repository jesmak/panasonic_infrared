"""The remote's powerful and quiet buttons.

They are buttons and not switches, as the message only toggles and nothing tells which way it went.
"""

from __future__ import annotations

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN
from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .entity import PanasonicEntity, unique_id
from .protocol import PanasonicCommand
from .teaching import entry_format

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add the buttons the remote has, and remove those that only the previous format had."""
    message_format = entry_format(entry.data)
    buttons = {"powerful": message_format.powerful, "quiet": message_format.quiet}
    async_add_entities(PanasonicButton(entry, key, message) for key, message in buttons.items() if message)
    registry = er.async_get(hass)
    for key, message in buttons.items():
        if not message and (entity_id := registry.async_get_entity_id(BUTTON_DOMAIN, DOMAIN, unique_id(entry, key))):
            registry.async_remove(entity_id)


class PanasonicButton(PanasonicEntity, ButtonEntity):
    """A button of the remote."""

    def __init__(self, entry: ConfigEntry, key: str, message: bytes) -> None:
        """Take the message the button sends."""
        super().__init__(entry, key)
        self._message = message

    async def async_press(self) -> None:
        """Send the message."""
        await self._send_command(PanasonicCommand(self._message))
