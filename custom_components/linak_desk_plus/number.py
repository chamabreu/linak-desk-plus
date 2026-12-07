"""Number platform: target height and editable memory positions."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LinakDeskConfigEntry, LinakDeskCoordinator
from .entity import LinakDeskEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LinakDeskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up number entities."""
    coordinator = entry.runtime_data
    entities: list[NumberEntity] = [LinakDeskTargetHeight(coordinator)]
    entities.extend(
        LinakDeskMemory(coordinator, slot)
        for slot in range(1, coordinator.memory_slots + 1)
    )
    async_add_entities(entities)


class _HeightNumber(LinakDeskEntity, NumberEntity):
    """A number in cm within the desk's travel range."""

    _attr_device_class = NumberDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS

    @property
    def native_min_value(self) -> float:
        """Lowest desk height."""
        return round(self._desk.min_mm / 10, 1)

    @property
    def native_max_value(self) -> float:
        """Highest desk height."""
        return round(self._desk.max_mm / 10, 1)


class LinakDeskTargetHeight(_HeightNumber):
    """Shows the current height; setting it moves the desk."""

    _attr_translation_key = "target_height"
    _attr_mode = NumberMode.SLIDER
    _attr_native_step = 0.5

    def __init__(self, coordinator: LinakDeskCoordinator) -> None:
        """Initialize the number."""
        super().__init__(coordinator, "target_height")

    @property
    def native_value(self) -> float | None:
        """Current height in cm."""
        return self._raw_to_cm(self._desk.state.height_raw)

    async def async_set_native_value(self, value: float) -> None:
        """Move the desk."""
        await self.coordinator.async_move_to_mm(value * 10)


class LinakDeskMemory(_HeightNumber):
    """A memory position stored in the desk controller."""

    _attr_translation_key = "memory"
    _attr_mode = NumberMode.BOX
    _attr_native_step = 0.1
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: LinakDeskCoordinator, slot: int) -> None:
        """Initialize the number."""
        super().__init__(coordinator, f"memory_{slot}")
        self._slot = slot
        self._attr_translation_placeholders = {"slot": str(slot)}

    @property
    def native_value(self) -> float | None:
        """Stored height in cm."""
        return self._raw_to_cm(self._desk.state.memories.get(self._slot))

    async def async_set_native_value(self, value: float) -> None:
        """Write the memory position to the desk."""
        await self.coordinator.async_save_memory(self._slot, value * 10)
