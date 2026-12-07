"""Cover platform: the desk itself (position = % of travel)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LinakDeskConfigEntry, LinakDeskCoordinator
from .desk import TRAVEL_RAW
from .entity import LinakDeskEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LinakDeskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the desk cover."""
    async_add_entities([LinakDeskCover(entry.runtime_data)])


class LinakDeskCover(LinakDeskEntity, CoverEntity):
    """The desk as a cover."""

    _attr_device_class = CoverDeviceClass.DAMPER
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )
    _attr_name = None
    _attr_translation_key = "desk"

    def __init__(self, coordinator: LinakDeskCoordinator) -> None:
        """Initialize the cover."""
        super().__init__(coordinator, None)

    @property
    def current_cover_position(self) -> int | None:
        """Position in percent of the travel range."""
        raw = self._desk.state.height_raw
        if raw is None:
            return None
        return max(0, min(100, round(100 * raw / TRAVEL_RAW)))

    @property
    def is_closed(self) -> bool | None:
        """Closed = lowest position."""
        position = self.current_cover_position
        return None if position is None else position == 0

    @property
    def is_opening(self) -> bool:
        """Moving up."""
        return self._desk.state.speed_raw > 0

    @property
    def is_closing(self) -> bool:
        """Moving down."""
        return self._desk.state.speed_raw < 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose height and memories in cm."""
        state = self._desk.state
        return {
            "height_cm": self._raw_to_cm(state.height_raw),
            "min_height_cm": round(self._desk.min_mm / 10, 1),
            "max_height_cm": round(self._desk.max_mm / 10, 1),
            **{
                f"memory_{slot}_cm": self._raw_to_cm(state.memories.get(slot))
                for slot in range(1, state.memory_slots + 1)
            },
        }

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Move all the way up."""
        await self.coordinator.async_move_up()

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Move all the way down."""
        await self.coordinator.async_move_down()

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop moving."""
        await self.coordinator.async_stop()

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Move to a position in percent."""
        position = int(kwargs[ATTR_POSITION])
        await self.coordinator.async_move_to_raw(round(position / 100 * TRAVEL_RAW))

    # Entity services ------------------------------------------------------

    async def async_move_to_height(self, height: float) -> None:
        """Service: move to an absolute height in cm."""
        await self.coordinator.async_move_to_mm(height * 10)

    async def async_goto_memory(self, slot: int) -> None:
        """Service: move to a memory position."""
        await self.coordinator.async_goto_memory(slot)

    async def async_save_memory(self, slot: int, height: float | None = None) -> None:
        """Service: store a height (default: current) in a memory slot."""
        await self.coordinator.async_save_memory(
            slot, None if height is None else height * 10
        )
