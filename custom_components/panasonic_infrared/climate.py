"""The heat pump as a climate entity.

The heat pump never answers, so the entity shows what was last sent, and remembers it over a restart without sending it
again.
"""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    FAN_AUTO,
    FAN_HIGH,
    FAN_LOW,
    FAN_MEDIUM,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, ATTR_UNIT_OF_MEASUREMENT, UnitOfTemperature
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoredExtraData, RestoreEntity
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import CONF_TEMPERATURE_SENSOR
from .entity import PanasonicEntity
from .protocol import MAX_TEMPERATURE, MIN_TEMPERATURE, AcState, Fan, Horizontal, Mode, PanasonicCommand, Vertical
from .teaching import entry_format

PARALLEL_UPDATES = 1

MODES = {HVACMode.HEAT_COOL: Mode.AUTO, HVACMode.HEAT: Mode.HEAT, HVACMode.COOL: Mode.COOL, HVACMode.DRY: Mode.DRY}
HVAC_MODES = {mode: hvac_mode for hvac_mode, mode in MODES.items()}
FANS = {
    FAN_AUTO: Fan.AUTO,
    FAN_LOW: Fan.LOW,
    "medium_low": Fan.MEDIUM_LOW,
    FAN_MEDIUM: Fan.MEDIUM,
    "medium_high": Fan.MEDIUM_HIGH,
    FAN_HIGH: Fan.HIGH,
}
VERTICALS = {
    "auto": Vertical.AUTO,
    "highest": Vertical.HIGHEST,
    "high": Vertical.HIGH,
    "middle": Vertical.MIDDLE,
    "low": Vertical.LOW,
    "lowest": Vertical.LOWEST,
}
HORIZONTALS = {
    "auto": Horizontal.AUTO,
    "far_left": Horizontal.FAR_LEFT,
    "left": Horizontal.LEFT,
    "middle": Horizontal.MIDDLE,
    "right": Horizontal.RIGHT,
    "far_right": Horizontal.FAR_RIGHT,
}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """Add the heat pump."""
    async_add_entities([PanasonicClimate(entry)])


def _name(names: dict[str, Any], value: Any) -> str:
    return next(name for name, known in names.items() if known == value)


class PanasonicClimate(PanasonicEntity, ClimateEntity, RestoreEntity):
    """A heat pump that is told things and never says anything back."""

    _attr_name = None
    _attr_assumed_state = True
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = MIN_TEMPERATURE
    _attr_max_temp = MAX_TEMPERATURE
    _attr_target_temperature_step = 1
    _attr_hvac_modes = [HVACMode.OFF, *MODES]
    _attr_fan_modes = list(FANS)
    _attr_swing_modes = list(VERTICALS)
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.SWING_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, entry: ConfigEntry) -> None:
        """Start from off, until the last state is restored."""
        super().__init__(entry, "heat_pump")
        self._temperature_sensor: str | None = entry.data.get(CONF_TEMPERATURE_SENSOR)
        self._format = entry_format(entry.data)
        if self._format.sideways:
            self._attr_supported_features |= ClimateEntityFeature.SWING_HORIZONTAL_MODE
            self._attr_swing_horizontal_modes = list(HORIZONTALS)
        self._show(AcState())

    @property
    def extra_restore_state_data(self) -> RestoredExtraData:
        """What was last sent, with the mode to turn on in."""
        return RestoredExtraData(asdict(self._ac))

    async def async_added_to_hass(self) -> None:
        """Restore the last state, and follow the temperature sensor."""
        await super().async_added_to_hass()
        if stored := await self.async_get_last_extra_data():
            data = stored.as_dict()
            self._show(
                AcState(
                    power=data["power"],
                    mode=Mode(data["mode"]),
                    temperature=data["temperature"],
                    fan=Fan(data["fan"]),
                    vertical=Vertical(data["vertical"]),
                    horizontal=Horizontal(data["horizontal"]),
                )
            )
        if self._temperature_sensor:
            self._read_temperature(self.hass.states.get(self._temperature_sensor))
            self.async_on_remove(async_track_state_change_event(self.hass, self._temperature_sensor, self._temperature_changed))

    @callback
    def _temperature_changed(self, event: Event[EventStateChangedData]) -> None:
        self._read_temperature(event.data["new_state"])
        self.async_write_ha_state()

    @callback
    def _read_temperature(self, state: State | None) -> None:
        try:
            self._attr_native_current_temperature = TemperatureConverter.convert(
                float(state.state), state.attributes.get(ATTR_UNIT_OF_MEASUREMENT), UnitOfTemperature.CELSIUS
            )
        except (AttributeError, ValueError):
            # No such sensor, or one that has no reading at the moment.
            self._attr_native_current_temperature = None

    @callback
    def _show(self, ac: AcState) -> None:
        self._ac = ac
        self._attr_hvac_mode = HVAC_MODES[ac.mode] if ac.power else HVACMode.OFF
        self._attr_native_target_temperature = ac.temperature
        self._attr_fan_mode = _name(FANS, ac.fan)
        self._attr_swing_mode = _name(VERTICALS, ac.vertical)
        self._attr_swing_horizontal_mode = _name(HORIZONTALS, ac.horizontal)

    async def _change(self, **changes: Any) -> None:
        """Send the new state. While the heat pump is off, a new temperature, fan speed or direction waits until it is started."""
        ac = replace(self._ac, **changes)
        if ac.power or "power" in changes:
            await self._send_command(PanasonicCommand(ac.message(self._format)))
        self._show(ac)
        self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Start in a mode, or stop."""
        await self._change(**self._mode_changes(hvac_mode))

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the temperature, and the mode when one is given with it."""
        mode = {}
        if hvac_mode := kwargs.get(ATTR_HVAC_MODE):
            # Home Assistant checks a mode that is set on its own, but not one that comes with a temperature.
            self._valid_mode_or_raise("hvac", hvac_mode, self.hvac_modes)
            mode = self._mode_changes(hvac_mode)
        await self._change(temperature=round(kwargs[ATTR_TEMPERATURE]), **mode)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set the fan speed."""
        await self._change(fan=FANS[fan_mode])

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        """Point the air up or down."""
        await self._change(vertical=VERTICALS[swing_mode])

    async def async_set_swing_horizontal_mode(self, swing_horizontal_mode: str) -> None:
        """Point the air left or right."""
        await self._change(horizontal=HORIZONTALS[swing_horizontal_mode])

    async def async_turn_on(self) -> None:
        """Start in the mode that was last on."""
        await self._change(power=True)

    async def async_turn_off(self) -> None:
        """Stop."""
        await self._change(power=False)

    @staticmethod
    def _mode_changes(hvac_mode: HVACMode) -> dict[str, Any]:
        return {"power": False} if hvac_mode == HVACMode.OFF else {"power": True, "mode": MODES[hvac_mode]}
