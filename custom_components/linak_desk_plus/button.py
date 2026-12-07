"""Button platform: connect/disconnect, go to / save memory positions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CONNECT_ERRORS, LinakDeskConfigEntry, LinakDeskCoordinator
from .entity import LinakDeskEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LinakDeskConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up buttons."""
    coordinator = entry.runtime_data
    entities: list[ButtonEntity] = [
        LinakDeskConnectionButton(coordinator, connect=True),
        LinakDeskConnectionButton(coordinator, connect=False),
    ]
    for slot in range(1, coordinator.memory_slots + 1):
        entities.append(
            LinakDeskMemoryButton(
                coordinator,
                slot,
                "goto_memory",
                lambda c, s=slot: c.async_goto_memory(s),
            )
        )
        entities.append(
            LinakDeskMemoryButton(
                coordinator,
                slot,
                "save_memory",
                lambda c, s=slot: c.async_save_memory(s),
                EntityCategory.CONFIG,
            )
        )
    async_add_entities(entities)


class LinakDeskConnectionButton(LinakDeskEntity, ButtonEntity):
    """Connect / disconnect button (always available)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: LinakDeskCoordinator, connect: bool) -> None:
        """Initialize the button."""
        key = "connect" if connect else "disconnect"
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._connect = connect

    @property
    def available(self) -> bool:
        """Always available."""
        return True

    async def async_press(self) -> None:
        """Connect or disconnect."""
        if not self._connect:
            await self.coordinator.async_disconnect()
            return
        try:
            connected = await self.coordinator.async_connect()
        except CONNECT_ERRORS as err:
            raise HomeAssistantError(f"Failed to connect: {err!r}") from err
        if not connected:
            raise HomeAssistantError("Desk not in range of any Bluetooth adapter")


class LinakDeskMemoryButton(LinakDeskEntity, ButtonEntity):
    """Go to / save a memory position."""

    def __init__(
        self,
        coordinator: LinakDeskCoordinator,
        slot: int,
        key: str,
        action: Callable[[LinakDeskCoordinator], Awaitable[None]],
        category: EntityCategory | None = None,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, f"{key}_{slot}")
        self._attr_translation_key = key
        self._attr_translation_placeholders = {"slot": str(slot)}
        self._attr_entity_category = category
        self._action = action

    async def async_press(self) -> None:
        """Run the action."""
        await self._action(self.coordinator)
