"""LINAK Desk Plus: IKEA Idåsen / LINAK desks with memory positions."""

from __future__ import annotations

import logging

import probatio

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth.match import ADDRESS, BluetoothCallbackMatcher
from homeassistant.components.cover import DOMAIN as COVER_DOMAIN
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_platform_entity_service
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_HEIGHT,
    ATTR_SLOT,
    DOMAIN,
    SERVICE_GOTO_MEMORY,
    SERVICE_MOVE_TO_HEIGHT,
    SERVICE_SAVE_MEMORY,
)
from .coordinator import CONNECT_ERRORS, LinakDeskConfigEntry, LinakDeskCoordinator
from .desk import MAX_MEMORY_SLOTS

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.COVER,
    Platform.NUMBER,
    Platform.SENSOR,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)

_HEIGHT_CM = probatio.All(probatio.Coerce(float), probatio.Range(min=0, max=200))
_SLOT = probatio.All(probatio.Coerce(int), probatio.Range(min=1, max=MAX_MEMORY_SLOTS))


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the entity services (on the desk cover entity)."""
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_MOVE_TO_HEIGHT,
        entity_domain=COVER_DOMAIN,
        schema={probatio.Required(ATTR_HEIGHT): _HEIGHT_CM},
        func="async_move_to_height",
    )
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_GOTO_MEMORY,
        entity_domain=COVER_DOMAIN,
        schema={probatio.Required(ATTR_SLOT): _SLOT},
        func="async_goto_memory",
    )
    async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SAVE_MEMORY,
        entity_domain=COVER_DOMAIN,
        schema={
            probatio.Required(ATTR_SLOT): _SLOT,
            probatio.Optional(ATTR_HEIGHT): _HEIGHT_CM,
        },
        func="async_save_memory",
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LinakDeskConfigEntry) -> bool:
    """Set up a desk from a config entry."""
    address: str = entry.data[CONF_ADDRESS].upper()

    coordinator = LinakDeskCoordinator(hass, entry, address)
    entry.runtime_data = coordinator

    try:
        connected = await coordinator.async_connect()
    except CONNECT_ERRORS as err:
        await coordinator.async_disconnect()
        raise ConfigEntryNotReady(f"Unable to connect to desk {address}: {err}") from err
    if not connected:
        await coordinator.async_disconnect()
        raise ConfigEntryNotReady(f"Desk {address} is not in range")

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def _async_bluetooth_callback(
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Reconnect when the desk is seen again (rate limited)."""
        if not coordinator.is_connected:
            entry.async_create_background_task(
                hass, coordinator.async_connect_if_expected(), f"{address} adv reconnect"
            )

    entry.async_on_unload(
        bluetooth.async_register_callback(
            hass,
            _async_bluetooth_callback,
            BluetoothCallbackMatcher({ADDRESS: address}),
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
    )

    async def _async_stop(event: Event) -> None:
        await coordinator.async_disconnect()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LinakDeskConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        coordinator = entry.runtime_data
        await coordinator.async_disconnect()
        bluetooth.async_rediscover_address(hass, coordinator.address)
    return unloaded
