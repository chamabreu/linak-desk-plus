"""Base entity for LINAK Desk Plus."""

from __future__ import annotations

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import LinakDeskCoordinator


class LinakDeskEntity(CoordinatorEntity[LinakDeskCoordinator]):
    """Common base for all desk entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LinakDeskCoordinator, key: str | None) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        address = coordinator.address
        self._attr_unique_id = address if key is None else f"{key}-{address}"
        self._attr_device_info = dr.DeviceInfo(
            manufacturer="LINAK",
            connections={(dr.CONNECTION_BLUETOOTH, address)},
        )
        self._desk = coordinator.desk

    @property
    def available(self) -> bool:
        """Available while the desk is connected."""
        return super().available and self._desk.is_connected

    def _raw_to_cm(self, raw: int | None) -> float | None:
        if raw is None:
            return None
        return round(self._desk.raw_to_mm(raw) / 10, 1)
