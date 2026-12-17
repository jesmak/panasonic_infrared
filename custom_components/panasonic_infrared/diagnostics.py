"""The message format for a bug report. Nothing about the home is included, such as the names of the entities."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_FORMAT, CONF_TAUGHT


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Return the format, and what was received when it was taught."""
    return {key: entry.data.get(key) for key in (CONF_FORMAT, CONF_TAUGHT)}
