"""Bluetooth protocol for LINAK DPG desks (IKEA Idåsen and similar).

Heights are kept in the desk's native unit: tenths of a millimetre above the
desk's base height. The base height itself is read from the controller.

DPG protocol (characteristic 99fa0011):
  read  -> write 7F <cmd> 00, reply via notification 01 <len> <payload>
  write -> write 7F <cmd> 80 <payload>
Commands: 0x80 capabilities, 0x81 base offset, 0x86 user id,
0x89..0x8C memory position 1..4. Offset and memory payloads are
<flag> <uint16 LE height>.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import logging
import struct

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.exc import BleakDBusError, BleakError
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    close_stale_connections_by_address,
    establish_connection,
)

_LOGGER = logging.getLogger(__name__)

UUID_COMMAND = "99fa0002-338a-1024-8a49-009c0215f78a"
UUID_DPG = "99fa0011-338a-1024-8a49-009c0215f78a"
UUID_HEIGHT = "99fa0021-338a-1024-8a49-009c0215f78a"
UUID_REFERENCE_INPUT = "99fa0031-338a-1024-8a49-009c0215f78a"

CMD_WAKEUP = b"\xfe\x00"
CMD_STOP = b"\xff\x00"
REFERENCE_INPUT_STOP = b"\x01\x80"

DPG_CAPABILITIES = 0x80
DPG_BASE_OFFSET = 0x81
DPG_USER_ID = 0x86
DPG_MEMORY_1 = 0x89
MAX_MEMORY_SLOTS = 4

DPG_RESPONSE_TIMEOUT = 3.0
PAIR_TIMEOUT = 30.0

# Fallback base height if the controller does not report one (Idåsen: 620 mm).
DEFAULT_BASE_MM = 620.0
# Travel range of the desk, in raw units (650 mm for the Idåsen).
TRAVEL_RAW = 6500

# Movement loop tuning (ported from the idasen library).
MOVE_LOOP_INTERVAL = 0.1
MOVE_TOLERANCE_RAW = 50  # 5 mm
MOVE_CONSECUTIVE_ZERO_SPEED = 2
MOVE_MAX_STALL_RETRIES = 3
MOVE_MAX_DURATION = 60.0


class DeskError(Exception):
    """Generic desk error."""


class DeskNotConnectedError(DeskError):
    """Desk is not connected."""


class DeskAuthError(DeskError):
    """Pairing / authentication with the desk failed."""


@dataclass
class DeskState:
    """Current known state of the desk."""

    height_raw: int | None = None
    speed_raw: int = 0
    base_mm: float = DEFAULT_BASE_MM
    memory_slots: int = MAX_MEMORY_SLOTS
    memories: dict[int, int | None] = field(default_factory=dict)
    capabilities: dict[str, bool | int] = field(default_factory=dict)


def _decode_dpg_height(payload: bytes | None) -> int | None:
    """Decode a <flag><uint16> DPG payload (offset / memory position)."""
    if payload is None or len(payload) < 3:
        return None
    value = struct.unpack_from("<H", payload, 1)[0]
    if value == 0xFFFF:
        return None
    return value


class LinakDesk:
    """A LINAK desk reachable through a Bleak client."""

    def __init__(
        self,
        name: str,
        update_callback: Callable[[], None] | None = None,
        disconnect_callback: Callable[[], None] | None = None,
    ) -> None:
        """Initialize the desk."""
        self.name = name
        self.state = DeskState()
        self._update_callback = update_callback or (lambda: None)
        self._disconnect_callback = disconnect_callback or (lambda: None)
        self._client: BleakClient | None = None
        self._dpg_lock = asyncio.Lock()
        self._dpg_future: asyncio.Future[bytes] | None = None
        self._moving = False
        self._move_task: asyncio.Task | None = None

    # ------------------------------------------------------------------ props

    @property
    def is_connected(self) -> bool:
        """Return True if the BLE link is up."""
        return self._client is not None and bool(self._client.is_connected)

    @property
    def is_moving(self) -> bool:
        """Return True while a move_to loop is running."""
        return self._moving

    def raw_to_mm(self, raw: int) -> float:
        """Convert raw desk units to absolute millimetres."""
        return self.state.base_mm + raw / 10

    def mm_to_raw(self, mm: float) -> int:
        """Convert absolute millimetres to raw desk units (clamped)."""
        raw = round((mm - self.state.base_mm) * 10)
        return max(0, min(TRAVEL_RAW, raw))

    @property
    def min_mm(self) -> float:
        """Lowest position in mm."""
        return self.state.base_mm

    @property
    def max_mm(self) -> float:
        """Highest position in mm."""
        return self.state.base_mm + TRAVEL_RAW / 10

    # ------------------------------------------------------------- connection

    async def connect(
        self,
        ble_device: BLEDevice,
        ble_device_callback: Callable[[], BLEDevice] | None = None,
    ) -> None:
        """Connect, pair, wake the controller up and read the desk setup."""
        if self.is_connected:
            return
        _LOGGER.debug("%s: connecting to %s", self.name, ble_device.address)
        await close_stale_connections_by_address(ble_device.address)
        client = await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            self.name,
            disconnected_callback=self._on_ble_disconnect,
            ble_device_callback=ble_device_callback,
        )
        self._client = client
        try:
            await self._handshake(client)
        except BaseException:
            self._client = None
            try:
                await client.disconnect()
            except BleakError:
                pass
            raise
        _LOGGER.info(
            "%s: connected (base %.1f mm, %d memory slots)",
            self.name,
            self.state.base_mm,
            self.state.memory_slots,
        )
        self._update_callback()

    async def _handshake(self, client: BleakClient) -> None:
        _LOGGER.debug("%s: pairing", self.name)
        try:
            async with asyncio.timeout(PAIR_TIMEOUT):
                await client.pair()
        except BleakDBusError as err:
            if err.dbus_error == "org.bluez.Error.AuthenticationFailed":
                raise DeskAuthError("Authentication failed") from err
            raise

        await client.start_notify(UUID_DPG, self._on_dpg_notify)

        # DPG1C controllers need byte 0 of the user id to be 1, otherwise
        # they ignore movement commands.
        user_id = await self.dpg_command(DPG_USER_ID)
        if user_id and user_id[0] != 1:
            new_id = bytes([1]) + bytes(user_id[1:])
            _LOGGER.debug("%s: setting user id to %s", self.name, new_id.hex())
            await self.dpg_command(DPG_USER_ID, new_id)
        await client.write_gatt_char(UUID_COMMAND, CMD_WAKEUP)

        caps = await self.dpg_command(DPG_CAPABILITIES)
        if caps:
            cap = caps[0]
            self.state.capabilities = {
                "memory_slots": cap & 7,
                "auto_up": bool(cap & 8),
                "auto_down": bool(cap & 16),
                "ble_allow": bool(cap & 32),
                "has_display": bool(cap & 64),
                "has_light": bool(cap & 128),
            }
            if 0 < cap & 7 <= MAX_MEMORY_SLOTS:
                self.state.memory_slots = cap & 7

        offset = _decode_dpg_height(await self.dpg_command(DPG_BASE_OFFSET))
        if offset is not None and offset > 0:
            self.state.base_mm = offset / 10

        await self.read_memories()

        height, speed = await self.read_height_speed()
        self.state.height_raw, self.state.speed_raw = height, speed
        await client.start_notify(UUID_HEIGHT, self._on_height_notify)

    async def disconnect(self) -> None:
        """Disconnect from the desk."""
        self._moving = False
        client, self._client = self._client, None
        if client is not None and client.is_connected:
            _LOGGER.debug("%s: disconnecting", self.name)
            await client.disconnect()

    def _on_ble_disconnect(self, client: BleakClient) -> None:
        if client is not self._client:
            return
        _LOGGER.debug("%s: disconnected", self.name)
        self._client = None
        self._moving = False
        self.state.speed_raw = 0
        self._disconnect_callback()

    def _require_client(self) -> BleakClient:
        if self._client is None or not self._client.is_connected:
            raise DeskNotConnectedError(f"{self.name} is not connected")
        return self._client

    # -------------------------------------------------------------------- DPG

    def _on_dpg_notify(self, _char: object, data: bytearray) -> None:
        future = self._dpg_future
        if future is not None and not future.done():
            future.set_result(bytes(data))
        else:
            _LOGGER.debug("%s: unsolicited DPG data %s", self.name, bytes(data).hex())

    async def dpg_command(self, command: int, data: bytes | None = None) -> bytes | None:
        """Run a DPG command and return the response payload (or None)."""
        client = self._require_client()
        if data is None:
            message = bytes([0x7F, command, 0x00])
        else:
            message = bytes([0x7F, command, 0x80]) + bytes(data)
        async with self._dpg_lock:
            future: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
            self._dpg_future = future
            try:
                await client.write_gatt_char(UUID_DPG, message, response=True)
                try:
                    async with asyncio.timeout(DPG_RESPONSE_TIMEOUT):
                        response = await future
                except TimeoutError:
                    # Some controllers only update the value without notifying.
                    response = bytes(await client.read_gatt_char(UUID_DPG))
            finally:
                self._dpg_future = None
        _LOGGER.debug(
            "%s: DPG 0x%02x %s -> %s", self.name, command, message.hex(), response.hex()
        )
        if len(response) < 2 or response[0] != 0x01:
            return None
        return response[2:]

    async def read_memory(self, slot: int) -> int | None:
        """Read memory slot (1-based) from the desk, raw units."""
        self._check_slot(slot)
        value = _decode_dpg_height(await self.dpg_command(DPG_MEMORY_1 + slot - 1))
        self.state.memories[slot] = value
        return value

    async def read_memories(self) -> None:
        """Read all memory slots."""
        for slot in range(1, self.state.memory_slots + 1):
            await self.read_memory(slot)

    async def write_memory(self, slot: int, raw: int) -> int | None:
        """Store a height (raw units) in a memory slot and read it back."""
        self._check_slot(slot)
        raw = max(0, min(TRAVEL_RAW, int(raw)))
        payload = bytes([0x01]) + struct.pack("<H", raw)
        await self.dpg_command(DPG_MEMORY_1 + slot - 1, payload)
        value = await self.read_memory(slot)
        self._update_callback()
        return value

    def _check_slot(self, slot: int) -> None:
        if not 1 <= slot <= self.state.memory_slots:
            raise DeskError(f"Memory slot {slot} does not exist")

    # ----------------------------------------------------------------- height

    def _on_height_notify(self, _char: object, data: bytearray) -> None:
        if len(data) != 4:
            return
        height, speed = struct.unpack("<Hh", data)
        self.state.height_raw, self.state.speed_raw = height, speed
        self._update_callback()

    async def read_height_speed(self) -> tuple[int, int]:
        """Read height (raw) and speed from the desk."""
        client = self._require_client()
        data = await client.read_gatt_char(UUID_HEIGHT)
        height, speed = struct.unpack("<Hh", data)
        return height, speed

    # --------------------------------------------------------------- movement

    async def move_to(self, target_raw: int) -> None:
        """Move to a height (raw units). Returns when the desk has stopped."""
        client = self._require_client()
        target_raw = max(0, min(TRAVEL_RAW, int(target_raw)))
        if self._moving:
            await self.stop()
            await asyncio.sleep(0.5)

        self._moving = True
        self._move_task = asyncio.current_task()
        try:
            async with asyncio.timeout(MOVE_MAX_DURATION):
                await self._move_loop(client, target_raw)
        finally:
            if self._move_task is asyncio.current_task():
                self._moving = False
                self._move_task = None

    async def _move_loop(self, client: BleakClient, target_raw: int) -> None:
        height, _ = await self.read_height_speed()
        if abs(height - target_raw) < MOVE_TOLERANCE_RAW:
            return
        _LOGGER.debug("%s: moving from %d to %d", self.name, height, target_raw)
        await client.write_gatt_char(UUID_COMMAND, CMD_WAKEUP)
        await client.write_gatt_char(UUID_COMMAND, CMD_STOP)

        data = struct.pack("<H", target_raw)
        zero_speed = 0
        stalls = 0
        while self._moving:
            await client.write_gatt_char(UUID_REFERENCE_INPUT, data)
            await asyncio.sleep(MOVE_LOOP_INTERVAL)
            height, speed = await self.read_height_speed()
            self.state.height_raw, self.state.speed_raw = height, speed
            self._update_callback()
            if speed == 0:
                zero_speed += 1
            else:
                zero_speed = 0
                stalls = 0
            if zero_speed >= MOVE_CONSECUTIVE_ZERO_SPEED:
                if abs(height - target_raw) < MOVE_TOLERANCE_RAW:
                    break
                stalls += 1
                if stalls >= MOVE_MAX_STALL_RETRIES:
                    _LOGGER.warning(
                        "%s: desk stalled at %d (target %d)", self.name, height, target_raw
                    )
                    break
                zero_speed = 0

    async def stop(self) -> None:
        """Stop any movement."""
        client = self._require_client()
        self._moving = False
        task = self._move_task
        if task is not None and task is not asyncio.current_task() and not task.done():
            try:
                await task
            except (BleakError, TimeoutError, DeskError):
                pass
        await asyncio.gather(
            client.write_gatt_char(UUID_COMMAND, CMD_STOP, response=False),
            client.write_gatt_char(
                UUID_REFERENCE_INPUT, REFERENCE_INPUT_STOP, response=False
            ),
        )
