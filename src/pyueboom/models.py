"""Bluetooth advertisements and GATT state for Ultimate Ears speakers."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from enum import StrEnum

from .const import AUDIO_CONNECTED_FLAG, MANUFACTURER_ID, PowerCommand, PowerState


class SpeakerModel(StrEnum):
    """Speaker families, independent of the user-assigned Bluetooth name."""

    BOOM = "BOOM"
    BOOM_2 = "BOOM 2"
    BOOM_3 = "BOOM 3"
    BOOM_4 = "BOOM 4"
    MEGABOOM = "MEGABOOM"
    MEGABOOM_3 = "MEGABOOM 3"
    MEGABOOM_4 = "MEGABOOM 4"
    HYPERBOOM = "HYPERBOOM"
    EPICBOOM = "EPICBOOM"
    EVERBOOM = "EVERBOOM"
    ROLL = "ROLL"
    BLAST = "BLAST"
    MEGABLAST = "MEGABLAST"


# The first two manufacturer bytes identify a color variant, not a protocol.
_COLORS: dict[SpeakerModel, Collection[int]] = {
    SpeakerModel.BOOM: (*range(3, 10), 0x0D, *range(0x1B, 0x20)),
    SpeakerModel.MEGABOOM: (*range(0x30, 0x34), 0x3F),
    SpeakerModel.BLAST: range(0x100, 0x106),
    SpeakerModel.MEGABLAST: range(0x106, 0x10C),
    SpeakerModel.ROLL: range(0x40, 0x46),
    SpeakerModel.BOOM_2: (*range(0x60, 0x67), 0x82),
    SpeakerModel.BOOM_3: (*range(0x110, 0x116), 0x11C, 0x11D),
    SpeakerModel.MEGABOOM_3: (*range(0x116, 0x11C), 0x11E, 0x11F),
    SpeakerModel.HYPERBOOM: (0x425, 0x42C, 0x43C),
    SpeakerModel.EPICBOOM: range(0x43D, 0x440),
    SpeakerModel.EVERBOOM: range(0x440, 0x445),
    SpeakerModel.MEGABOOM_4: range(0x455, 0x45A),
    SpeakerModel.BOOM_4: range(0x46A, 0x46F),
}
_MODEL_BY_COLOR = {color: model for model, colors in _COLORS.items() for color in colors}


UE_SERVICE_UUID = "0000fe61-0000-1000-8000-00805f9b34fb"
# The Bluetooth stack reads the two-byte product ID as a little-endian company ID.
_BLAST_IDS = {0x0103: SpeakerModel.MEGABLAST, 0x0203: SpeakerModel.BLAST}


def normalize_mac(mac: str) -> str:
    """Return ``mac`` as upper-case ``AA:BB:CC:DD:EE:FF``.

    Raises ValueError for anything that isn't 6 hex bytes.
    """
    digits = mac.replace(":", "").replace("-", "").strip().upper()
    if len(digits) != 12 or any(c not in "0123456789ABCDEF" for c in digits):
        raise ValueError(f"Invalid Bluetooth address: {mac!r}")
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def build_power_payload(host_mac: str, command: PowerCommand) -> bytes:
    """Return the 7-byte power characteristic payload."""
    return bytes.fromhex(normalize_mac(host_mac).replace(":", "")) + bytes([command])


def _mac_from_bytes(data: bytes) -> str:
    return ":".join(f"{b:02X}" for b in data)


@dataclass(frozen=True, slots=True)
class UEBoomAdvertisement:
    """Fields decoded from Ultimate Ears manufacturer data.

    Layout seen on a BOOM 3 (19 bytes)::

        01 10 64 00 40 02 000000000000 C0288D001122 28
              ^^    ^^    ^^^^^^^^^^^^ ^^^^^^^^^^^^
              |     |     |            speaker address
              |     |     last host while in standby, zeros while on
              |     power state (see PowerState)
              battery percent
    """

    raw: bytes = field(repr=False, compare=False)
    battery_level: int | None
    power_state: int
    last_host: str | None = field(repr=False)
    speaker_address: str = field(repr=False)
    model: SpeakerModel | None = None
    is_charging: bool | None = None
    supports_serial_discovery: bool = False

    @property
    def is_on(self) -> bool:
        """Return True if the speaker reports it is on."""
        if self.model in _BLAST_IDS.values():
            return bool(self.power_state & 0x80)
        return bool(self.power_state & 0xE0)

    @property
    def supports_ble_wake(self) -> bool:
        """Return whether this model uses the BOOM wake protocol."""
        return self.model not in _BLAST_IDS.values()

    @property
    def supports_ble_power(self) -> bool:
        """ROLL uses a separate Classic command for standby."""
        return self.supports_ble_wake and self.model != SpeakerModel.ROLL

    @property
    def audio_connected(self) -> bool:
        """Return True if the speaker has an audio (A2DP) connection."""
        return bool(self.power_state & AUDIO_CONNECTED_FLAG)

    @classmethod
    def from_manufacturer_data(
        cls,
        manufacturer_data: dict[int, bytes],
        *,
        address: str | None = None,
        service_uuids: Collection[str] = (),
    ) -> UEBoomAdvertisement | None:
        """Decode an advertisement. Passive scans omit the embedded address."""
        if address and UE_SERVICE_UUID in service_uuids:
            for company, expected in _BLAST_IDS.items():
                data = manufacturer_data.get(company)
                if (
                    data
                    and len(data) == 13
                    and _MODEL_BY_COLOR.get(int.from_bytes(data[:2])) == expected
                ):
                    return cls(
                        raw=bytes(data),
                        battery_level=data[2] if data[2] <= 100 else None,
                        power_state=data[4],
                        last_host=None,
                        speaker_address=normalize_mac(address),
                        model=expected,
                    )
        data = manufacturer_data.get(MANUFACTURER_ID)
        if not data or len(data) not in (13, 18, 19):
            return None
        model = _MODEL_BY_COLOR.get(int.from_bytes(data[:2]))
        if model in _BLAST_IDS.values():
            return None
        if len(data) == 13:
            if not address or model is None:
                return None
            speaker = normalize_mac(address)
        else:
            speaker = _mac_from_bytes(data[12:18])
            if address and speaker != normalize_mac(address):
                return None
        last_host = data[6:12]
        percent = data[2] & 0x7F
        return cls(
            raw=bytes(data),
            battery_level=percent if percent <= 100 else None,
            power_state=data[4],
            last_host=_mac_from_bytes(last_host) if any(last_host) else None,
            speaker_address=speaker,
            model=model,
            is_charging=bool(data[2] & 0x80),
            # An unfamiliar color needs the UE service and matching embedded address.
            supports_serial_discovery=model is not None
            or (address is not None and UE_SERVICE_UUID in service_uuids),
        )


@dataclass(frozen=True, slots=True)
class UEBoomState:
    """State read from the speaker over GATT."""

    power_state: int
    battery_level: int | None = None
    name: str | None = None
    serial_number: str | None = field(default=None, repr=False)
    firmware: bytes | None = None

    @property
    def is_on(self) -> bool:
        """Return True if the speaker reports it is on."""
        return self.power_state != PowerState.STANDBY

    @property
    def audio_connected(self) -> bool:
        """Return True if the speaker has an audio (A2DP) connection."""
        return bool(self.power_state & AUDIO_CONNECTED_FLAG)

    @property
    def firmware_version(self) -> str | None:
        """Firmware bytes joined with dots, as reported (e.g. ``1.1.0.24``)."""
        if self.firmware is None:
            return None
        return ".".join(str(b) for b in self.firmware)
