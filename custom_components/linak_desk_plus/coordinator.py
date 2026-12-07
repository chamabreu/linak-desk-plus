"""Coordinator for the LINAK Desk Plus integration."""

from __future__ import annotations

import asyncio
import logging
import time

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .desk import TRAVEL_RAW, DeskError, DeskState, LinakDesk

_LOGGER = logging.getLogger(__name__)

type LinakDeskConfigEntry = ConfigEntry[LinakDeskCoordinator]

UPDATE_DEBOUNCE_TIME = 0.2
MIN_RECONNECT_INTERVAL = 10.0
MAX_RECONNECT_DELAY = 120.0

CONNECT_ERRORS = (BleakError, TimeoutError, DeskError)


class LinakDeskCoordinator(DataUpdateCoordinator[DeskState]):
    """Owns the desk connection and exposes its state."""

    config_entry: LinakDeskConfigEntry

    def __init__(
        self, hass: HomeAssistant, config_entry: LinakDeskConfigEntry, address: str
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass, _LOGGER, config_entry=config_entry, name=config_entry.title
        )
        self.address = address
        self.desk = LinakDesk(
            config_entry.title, self._handle_desk_update, self._handle_desk_disconnect
        )
        self.data = self.desk.state

        self._expected_connected = False
        self._connect_lock = asyncio.Lock()
        self._last_attempt = 0.0
        self._reconnect_delay = 5.0
        self._cancel_reconnect: CALLBACK_TYPE | None = None
        self._move_task: asyncio.Task | None = None

        self._debouncer = Debouncer(
            hass=hass,
            logger=_LOGGER,
            cooldown=UPDATE_DEBOUNCE_TIME,
            immediate=True,
            function=callback(lambda: self.async_set_updated_data(self.desk.state)),
        )

    # ------------------------------------------------------------- connection

    @property
    def is_connected(self) -> bool:
        """Return True if the desk is connected."""
        return self.desk.is_connected

    def _ble_device(self) -> BLEDevice | None:
        return bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )

    async def async_connect(self) -> bool:
        """Connect and keep the desk connected. Raises on failure."""
        self._expected_connected = True
        return await self._async_try_connect(raise_on_error=True)

    async def async_disconnect(self) -> None:
        """Disconnect and stay disconnected."""
        self._expected_connected = False
        self._cancel_pending_reconnect()
        await self.desk.disconnect()
        self.async_update_listeners()

    async def async_connect_if_expected(self) -> None:
        """Reconnect (rate limited) if the desk should be connected."""
        if (
            not self._expected_connected
            or self.desk.is_connected
            or self._connect_lock.locked()
            or time.monotonic() - self._last_attempt < MIN_RECONNECT_INTERVAL
        ):
            return
        await self._async_try_connect(raise_on_error=False)

    async def _async_try_connect(self, raise_on_error: bool) -> bool:
        async with self._connect_lock:
            if self.desk.is_connected:
                return True
            self._last_attempt = time.monotonic()
            ble_device = self._ble_device()
            if ble_device is None:
                _LOGGER.debug("No connectable BLE device for %s", self.address)
                self._schedule_reconnect()
                return False
            try:
                await self.desk.connect(ble_device, self._ble_device)
            except CONNECT_ERRORS as err:
                _LOGGER.debug("Connecting to %s failed: %r", self.address, err)
                self._schedule_reconnect()
                if raise_on_error:
                    raise
                return False
        self._reconnect_delay = 5.0
        self._cancel_pending_reconnect()
        self.async_update_listeners()
        return True

    @callback
    def _schedule_reconnect(self) -> None:
        if not self._expected_connected or self._cancel_reconnect is not None:
            return
        delay = self._reconnect_delay
        self._reconnect_delay = min(self._reconnect_delay * 2, MAX_RECONNECT_DELAY)
        _LOGGER.debug("Reconnecting to %s in %.0fs", self.address, delay)

        @callback
        def _reconnect(_now: object) -> None:
            self._cancel_reconnect = None
            self.config_entry.async_create_background_task(
                self.hass,
                self._async_try_connect(raise_on_error=False),
                f"{self.address} reconnect",
            )

        self._cancel_reconnect = async_call_later(self.hass, delay, _reconnect)

    @callback
    def _cancel_pending_reconnect(self) -> None:
        if self._cancel_reconnect is not None:
            self._cancel_reconnect()
            self._cancel_reconnect = None

    @callback
    def _handle_desk_update(self) -> None:
        self._debouncer.async_schedule_call()

    @callback
    def _handle_desk_disconnect(self) -> None:
        self.async_update_listeners()
        if self._expected_connected:
            _LOGGER.info("%s disconnected unexpectedly, reconnecting", self.name)
            self._reconnect_delay = 2.0
            self._schedule_reconnect()

    async def _async_update_data(self) -> DeskState:
        """Manual refresh: re-read height and memories."""
        if self.desk.is_connected:
            try:
                height, speed = await self.desk.read_height_speed()
                self.desk.state.height_raw, self.desk.state.speed_raw = height, speed
                await self.desk.read_memories()
            except CONNECT_ERRORS as err:
                _LOGGER.debug("Refresh failed: %r", err)
        return self.desk.state

    # --------------------------------------------------------------- movement

    def _require_connected(self) -> None:
        if not self.desk.is_connected:
            raise HomeAssistantError(f"{self.name} is not connected")

    async def async_move_to_raw(self, target_raw: int) -> None:
        """Start moving to a raw height in the background."""
        self._require_connected()
        if self._move_task is not None and not self._move_task.done():
            await self.async_stop()
        self._move_task = self.config_entry.async_create_background_task(
            self.hass, self._async_run_move(target_raw), f"{self.address} move"
        )

    async def _async_run_move(self, target_raw: int) -> None:
        try:
            await self.desk.move_to(target_raw)
        except CONNECT_ERRORS as err:
            _LOGGER.warning("Moving %s failed: %r", self.name, err)
        finally:
            self.desk.state.speed_raw = 0
            self._debouncer.async_schedule_call()

    async def async_move_to_mm(self, height_mm: float) -> None:
        """Move to an absolute height in mm."""
        await self.async_move_to_raw(self.desk.mm_to_raw(height_mm))

    async def async_move_up(self) -> None:
        """Move to the top."""
        await self.async_move_to_raw(TRAVEL_RAW)

    async def async_move_down(self) -> None:
        """Move to the bottom."""
        await self.async_move_to_raw(0)

    async def async_stop(self) -> None:
        """Stop moving."""
        self._require_connected()
        try:
            await self.desk.stop()
        except CONNECT_ERRORS as err:
            raise HomeAssistantError(f"Failed to stop {self.name}: {err}") from err

    # ----------------------------------------------------------------- memory

    @property
    def memory_slots(self) -> int:
        """Number of memory slots of the desk."""
        return self.desk.state.memory_slots

    async def async_goto_memory(self, slot: int) -> None:
        """Move to the height stored in a memory slot."""
        self._require_connected()
        try:
            raw = await self.desk.read_memory(slot)
        except CONNECT_ERRORS as err:
            raise HomeAssistantError(f"Failed to read memory {slot}: {err}") from err
        if raw is None:
            raise HomeAssistantError(f"Memory {slot} is not set")
        await self.async_move_to_raw(raw)

    async def async_save_memory(self, slot: int, height_mm: float | None = None) -> None:
        """Store a height (default: current height) in a memory slot."""
        self._require_connected()
        try:
            if height_mm is None:
                raw, _ = await self.desk.read_height_speed()
            else:
                raw = self.desk.mm_to_raw(height_mm)
            stored = await self.desk.write_memory(slot, raw)
        except CONNECT_ERRORS as err:
            raise HomeAssistantError(f"Failed to save memory {slot}: {err}") from err
        if stored is None or abs(stored - raw) > 10:
            raise HomeAssistantError(
                f"Desk did not store memory {slot} (wanted {raw}, read back {stored})"
            )
        self.async_set_updated_data(self.desk.state)
