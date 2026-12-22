"""Follows the entities in the settings when their IDs change, as Home Assistant leaves the old IDs there."""

from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED, EventEntityRegistryUpdatedData


def with_new_id(settings: Mapping[str, Any], old: str, new: str) -> dict[str, Any]:
    """Return the settings with the new ID wherever one is the old ID, or a list that has it."""

    def _renamed(value: Any) -> Any:
        if isinstance(value, list):
            return [new if item == old else item for item in value]
        return new if value == old else value

    return {key: _renamed(value) for key, value in settings.items()}


@callback
def async_follow_renames(hass: HomeAssistant, domain: str, renamed: Callable[[ConfigEntry, str, str], None] | None = None) -> None:
    """Change the settings of the integration's entries when an entity in them is renamed, and reload those entries.

    Called once, in async_setup, so that it also hears of a rename while an entry is reloaded or waits to be set up again.
    What a loaded entry stores by an entity's ID is moved to the new one in renamed, before the reload.
    """

    async def _follow(entry: ConfigEntry, old: str, new: str) -> None:
        # Home Assistant holds the lock while it sets an entry up or reloads it. A rename in the middle of that waits, as
        # the settings may have been read already, and what is stored can be moved only once the entry is loaded.
        async with entry.setup_lock:
            parts = [entry.data, entry.options, *(subentry.data for subentry in entry.subentries.values())]
            if all(with_new_id(part, old, new) == part for part in parts):
                return
            if renamed and entry.state is ConfigEntryState.LOADED:
                renamed(entry, old, new)
            # An entry that listens to its changes reloads itself.
            reload = not entry.update_listeners and entry.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY)
            for subentry in list(entry.subentries.values()):
                hass.config_entries.async_update_subentry(entry, subentry, data=with_new_id(subentry.data, old, new))
            hass.config_entries.async_update_entry(
                entry, data=with_new_id(entry.data, old, new), options=with_new_id(entry.options, old, new)
            )
        if reload:
            hass.config_entries.async_schedule_reload(entry.entry_id)

    @callback
    def _registry_changed(event: Event[EventEntityRegistryUpdatedData]) -> None:
        if old := event.data.get("old_entity_id"):
            for entry in hass.config_entries.async_entries(domain):
                hass.async_create_task(_follow(entry, old, event.data["entity_id"]), f"{domain} follows a rename")

    hass.bus.async_listen(EVENT_ENTITY_REGISTRY_UPDATED, _registry_changed)
