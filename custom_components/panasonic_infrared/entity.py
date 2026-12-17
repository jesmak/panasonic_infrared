"""What the heat pump's entities share."""

from __future__ import annotations

from homeassistant.components.infrared import InfraredEmitterConsumerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo

from .const import CONF_EMITTER, DOMAIN


class PanasonicEntity(InfraredEmitterConsumerEntity):
    """An entity that sends through the infrared emitter, and is available when the emitter is."""

    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        """Take the emitter from the settings."""
        self._infrared_emitter_entity_id = entry.data[CONF_EMITTER]
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Panasonic")
