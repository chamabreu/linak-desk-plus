"""Sensor platform: desk height."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LinakDeskConfigEntry, LinakDeskCoordinator
from .entity import LinakDeskEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LinakDeskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the height sensor."""
    async_add_entities([LinakDeskHeightSensor(entry.runtime_data)])


class LinakDeskHeightSensor(LinakDeskEntity, SensorEntity):
    """Current desk height."""

    _attr_translation_key = "height"
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: LinakDeskCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "height")

    @property
    def native_value(self) -> float | None:
        """Height in cm."""
        return self._raw_to_cm(self._desk.state.height_raw)
