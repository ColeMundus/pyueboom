"""High-level UE BOOM speaker API."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TYPE_CHECKING

from ._linux import connect_rfcomm
from .const import (
    BATTERY_CHAR_UUID,
    FIRMWARE_CHAR_UUID,
    NAME_CHAR_UUID,
    POWER_CHAR_UUID,
    SERIAL_CHAR_UUID,
    STATE_CHAR_UUID,
    ZERO_MAC,
    PowerCommand,
)
from .controls import SpeakerControls
from .exceptions import (
    CharacteristicMissingError,
    ProtocolError,
    UEBoomConnectionError,
    UnsupportedFeatureError,
)
from .legacy import LegacyControls
from .models import (
    SpeakerModel,
    UEBoomAdvertisement,
    UEBoomState,
    build_power_payload,
    normalize_mac,
)
from .transport import Connection, TransportMode, open_connection

if TYPE_CHECKING:
    from bleak.backends.device import BLEDevice
    from bleak.backends.scanner import AdvertisementData

_LOGGER = logging.getLogger(__name__)

#: Connection attempts per operation. The speaker sometimes drops the first LE
#: connection right after a power change.
ATTEMPTS = 3


def _decode_str(data: bytes) -> str:
    return data.split(b"\x00", 1)[0].decode("utf-8", errors="replace")


def _battery_percent(data: bytes) -> int | None:
    return data[0] if len(data) == 1 and data[0] <= 100 else None


class UEBoom:
    """An Ultimate Ears speaker with BLE and optional Classic serial controls.

    ``host_mac`` goes into power commands. The speaker connects for audio to the
    host with that address, or to its last host if it is all zeros (the default).
    """

    def __init__(
        self,
        address_or_device: str | BLEDevice,
        *,
        host_mac: str | None = None,
        adapter_address: str | None = None,
        transport: TransportMode = "auto",
        timeout: float = 10.0,
    ) -> None:
        if isinstance(address_or_device, str):
            self._address = normalize_mac(address_or_device)
            self._ble_device: BLEDevice | None = None
        else:
            self._address = normalize_mac(address_or_device.address)
            self._ble_device = address_or_device
        self.host_mac = normalize_mac(host_mac) if host_mac else ZERO_MAC
        self.adapter_address = normalize_mac(adapter_address) if adapter_address else None
        self.transport: TransportMode = transport
        self.timeout = timeout
        self._advertisement: UEBoomAdvertisement | None = None
        self._state: UEBoomState | None = None
        self._callbacks: list[Callable[[], None]] = []
        self._op_lock = asyncio.Lock()
        self._uses_legacy: bool | None = None

    @classmethod
    async def discover(cls, *, timeout: float = 5) -> list[UEBoom]:
        """Scan for known speaker advertisements on the local Bluetooth adapter."""
        from bleak import BleakScanner
        from bleak.exc import BleakError

        try:
            nearby = await BleakScanner.discover(timeout=timeout, return_adv=True)
        except (BleakError, OSError) as err:
            raise UEBoomConnectionError(f"Bluetooth scan failed: {err}") from err
        speakers = []
        for device, advertisement in nearby.values():
            try:
                speaker = cls(device)
            except ValueError:
                # The public API requires a Bluetooth address, not a platform UUID.
                continue
            speaker.set_ble_device_and_advertisement_data(device, advertisement)
            adv = speaker.advertisement
            if adv and (adv.model or adv.supports_serial_discovery):
                speakers.append(speaker)
        return speakers

    @property
    def address(self) -> str:
        """Bluetooth address of the speaker."""
        return self._address

    @property
    def advertisement(self) -> UEBoomAdvertisement | None:
        """Most recent decoded advertisement, if any."""
        return self._advertisement

    @property
    def model(self) -> SpeakerModel | None:
        """Model identified by the advertisement, when known."""
        return self._advertisement.model if self._advertisement else None

    @property
    def is_charging(self) -> bool | None:
        """Charging flag, including fully charged on external power."""
        return self._advertisement.is_charging if self._advertisement else None

    @property
    def state(self) -> UEBoomState | None:
        """Most recent state read over GATT, if any."""
        return self._state

    @property
    def is_on(self) -> bool | None:
        """Advertised power state, falling back to GATT before the first report."""
        if self._advertisement is not None:
            return self._advertisement.is_on
        if self._state is not None:
            return self._state.is_on
        return None

    @property
    def audio_connected(self) -> bool | None:
        """Whether the speaker has an audio (A2DP) connection to some host."""
        if self._advertisement is not None:
            return self._advertisement.audio_connected
        if self._state is not None:
            return self._state.audio_connected
        return None

    @property
    def battery_level(self) -> int | None:
        """Display percentage from advertisements, falling back to raw GATT charge."""
        if self._advertisement is not None:
            return self._advertisement.battery_level
        if self._state is not None:
            return self._state.battery_level
        return None

    def register_callback(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Call ``callback`` whenever the state changes; returns an unsubscribe function."""
        self._callbacks.append(callback)
        return lambda: self._callbacks.remove(callback)

    def _fire(self) -> None:
        for callback in list(self._callbacks):
            callback()

    def set_ble_device_and_advertisement_data(
        self, ble_device: BLEDevice, advertisement_data: AdvertisementData
    ) -> None:
        """Feed a new advertisement (e.g. from a scanner callback)."""
        if ble_device.address.upper() != self.address:
            return
        adv = UEBoomAdvertisement.from_manufacturer_data(
            advertisement_data.manufacturer_data,
            address=self.address,
            service_uuids=getattr(advertisement_data, "service_uuids", ()),
        )
        if adv is None:
            return
        self._ble_device = ble_device
        previous, self._advertisement = self._advertisement, adv
        if adv != previous:
            self._fire()

    async def _run[T](self, op: Callable[[Connection], Awaitable[T]]) -> T:
        last: Exception | None = None
        async with self._op_lock:
            for attempt in range(1, ATTEMPTS + 1):
                try:
                    async with open_connection(
                        self._address,
                        self._ble_device,
                        mode=self.transport,
                        adapter_address=self.adapter_address,
                        timeout=self.timeout,
                    ) as conn:
                        return await op(conn)
                except UEBoomConnectionError as ex:
                    last = ex
                    _LOGGER.debug("%s: attempt %s failed: %s", self._address, attempt, ex)
                    # EBUSY (another LE connection attempt pending on the adapter) and
                    # first-connect drops clear up within a second or two.
                    if attempt < ATTEMPTS:
                        await asyncio.sleep(1.0 * attempt)
        assert last is not None
        raise last

    @contextlib.asynccontextmanager
    async def _serial(
        self, channel: int
    ) -> AsyncIterator[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
        async with self._op_lock:
            sock = await connect_rfcomm(self.address, self.adapter_address, channel, self.timeout)
            try:
                reader, writer = await asyncio.open_connection(sock=sock)
            except BaseException:
                sock.close()
                raise
            try:
                yield reader, writer
            finally:
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()

    @contextlib.asynccontextmanager
    async def controls(self, *, channel: int = 1) -> AsyncIterator[SpeakerControls]:
        """Identify the serial protocol once and refresh capabilities on each connection."""
        if self._advertisement and not self._advertisement.supports_serial_discovery:
            raise UnsupportedFeatureError("Speaker does not support serial discovery")
        async with self._serial(channel) as (reader, writer):
            if self._uses_legacy is not False:
                legacy = LegacyControls(reader, writer, timeout=self.timeout)
                if self._uses_legacy or await legacy.identify():
                    self._uses_legacy = True
                    yield SpeakerControls(legacy, {})
                    return
            controls = await SpeakerControls.discover(reader, writer, timeout=self.timeout)
            self._uses_legacy = False
            yield controls

    @contextlib.asynccontextmanager
    async def legacy_controls(
        self, *, channel: int = 1, mini: bool = False
    ) -> AsyncIterator[LegacyControls]:
        """Open a legacy Classic session without sending a Centurion++ probe."""
        async with self._serial(channel) as (reader, writer):
            yield LegacyControls(reader, writer, mini=mini, timeout=self.timeout)

    async def update(self) -> UEBoomState:
        """Connect and read power state, battery and device information."""

        async def op(conn: Connection) -> UEBoomState:
            power = await conn.read(STATE_CHAR_UUID)
            if len(power) != 1:
                raise ProtocolError("Invalid GATT power state")
            extra: dict[str, object] = {}
            for key, uuid, conv in (
                ("battery_level", BATTERY_CHAR_UUID, _battery_percent),
                ("name", NAME_CHAR_UUID, _decode_str),
                ("serial_number", SERIAL_CHAR_UUID, _decode_str),
                ("firmware", FIRMWARE_CHAR_UUID, bytes),
            ):
                with contextlib.suppress(CharacteristicMissingError):
                    extra[key] = conv(await conn.read(uuid))
            return UEBoomState(power_state=power[0], **extra)  # type: ignore[arg-type]

        self._state = await self._run(op)
        self._fire()
        return self._state

    async def _power(self, command: PowerCommand) -> None:
        adv = self._advertisement
        if adv and (
            not adv.supports_ble_wake
            or (command == PowerCommand.OFF and not adv.supports_ble_power)
        ):
            raise CharacteristicMissingError("This speaker does not support that BLE power command")
        payload = build_power_payload(self.host_mac, command)

        async def op(conn: Connection) -> None:
            await conn.write(POWER_CHAR_UUID, payload)

        _LOGGER.debug("%s: power %s", self._address, command.name)
        await self._run(op)

    async def power_on(self) -> None:
        """Wake the speaker from standby."""
        await self._power(PowerCommand.ON)

    async def power_off(self) -> None:
        """Put the speaker into standby."""
        await self._power(PowerCommand.OFF)
