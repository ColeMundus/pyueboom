"""Speaker settings discovered over Bluetooth Classic."""

from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING

from .exceptions import ProtocolError, UnsupportedFeatureError
from .protocol import Session

if TYPE_CHECKING:
    from .legacy import LegacyControls


class Feature(IntEnum):
    """Stable feature identifiers. The wire indices vary by model and firmware."""

    DEVICE_INFO = 0x0100
    NAME = 0x0101
    BATTERY = 0x0104
    REMOTE_WAKE = 0x0106
    AUTO_SLEEP = 0x0108
    SOUNDS = 0x0109
    VOLUME = 0x0200
    EQUALIZER = 0x0201
    PARTY_UP = 0x0204
    ALARM = 0x0206
    SOURCE = 0x0209
    ADAPTIVE_EQ = 0x020B


class Preset(IntEnum):
    """Equalizer modes used by the BOOM app."""

    VOICES = 0
    CRAMPED_SPACES = 1
    BASS_JUMP = 2
    STANDARD = 3
    CUSTOM = 4
    BASS_BOOST = 5
    OUTDOOR = 6
    GAME_CINEMA = 7
    PODCAST = 8
    VOCAL = 9
    REFLECTIVE_ROOM = 10
    DEEP_RELAX = 12
    PODCAST_VOCAL = 13


@dataclass(frozen=True, slots=True)
class Equalizer:
    """Selected preset and five signed band values, from low to high."""

    preset: Preset | None
    bands: tuple[int, ...]


class Source(IntEnum):
    """Selectable audio inputs."""

    BLUETOOTH_1 = 0
    BLUETOOTH_2 = 1
    AUX = 2
    OPTICAL = 3


@dataclass(frozen=True, slots=True)
class Battery:
    """Charge percentage shown to the user and the underlying cell reading."""

    level: int
    raw_level: int
    is_charging: bool


@dataclass(frozen=True, slots=True)
class SpeakerSettings:
    """Settings that can be controlled on this speaker. Absent controls are None."""

    sources: tuple[Source, ...] = ()
    source: Source | None = None
    presets: tuple[Preset, ...] = ()
    preset: Preset | None = None
    adaptive_eq: bool | None = None
    sounds: bool | None = None
    auto_sleep: int | None = None
    volume: int | None = None
    volume_max: int = 31


def _setting(value: int, maximum: int) -> bytes:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"Expected an integer between 0 and {maximum}")
    return bytes([value])


def _switch(enabled: bool) -> bytes:
    if not isinstance(enabled, bool):
        raise ValueError("Expected a boolean")
    return bytes([enabled])


def _flag(data: bytes) -> bool:
    if not data or data[0] not in (0, 1):
        raise ProtocolError("Invalid switch state")
    return bool(data[0])


def _byte(data: bytes) -> int:
    if len(data) != 1:
        raise ProtocolError("Expected one byte")
    return data[0]


class SpeakerControls:
    """One control session. The caller owns the connected serial stream."""

    def __init__(
        self, session: Session | LegacyControls, features: dict[int, tuple[int, int]]
    ) -> None:
        self._session = session
        self._features = features

    @classmethod
    async def discover(
        cls, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, *, timeout: float = 5
    ) -> SpeakerControls:
        """Read the feature table before sending any device-specific commands."""
        session = Session(reader, writer, timeout)
        info = await session.request(0, 0, b"\x00\x01")
        if len(info) != 3 or not info[0]:
            raise ProtocolError("Invalid feature set index")
        count = _byte(await session.request(info[0], 0))
        table: dict[int, tuple[int, int]] = {}
        while len(table) < count:
            page = await session.request(info[0], 1, bytes([len(table)]))
            if not page or not page[0] or len(page) != 1 + 4 * page[0]:
                raise ProtocolError("Invalid feature page")
            for feature, _flags, version in struct.iter_unpack(">HBB", page[1:]):
                if feature in table or len(table) >= count:
                    raise ProtocolError("Inconsistent feature count")
                table[feature] = (len(table), version)
        if table.get(0, (-1,))[0] != 0 or table.get(1, (-1,))[0] != info[0]:
            raise ProtocolError("Inconsistent feature indices")
        return cls(session, table)

    @property
    def features(self) -> frozenset[Feature]:
        """Recognized features in the Centurion++ table."""
        return frozenset(feature for feature in Feature if self.supports(feature))

    def supports(self, feature: Feature, *, version: int = 1) -> bool:
        """Check the minimum version required for a control."""
        info = self._features.get(feature)
        return info is not None and info[1] >= version

    async def _request(
        self, feature: Feature, function: int = 0, data: bytes = b"", *, version: int = 1
    ) -> bytes:
        info = self._features.get(feature)
        if not info or info[1] < version or not isinstance(self._session, Session):
            raise UnsupportedFeatureError(f"{feature.name} v{version} is unavailable")
        return await self._session.request(info[0], function, data)

    async def get_settings(self) -> SpeakerSettings:
        """Read only the controls the firmware supports for both reading and writing."""
        if not isinstance(self._session, Session):
            return await self._session.get_settings()
        sources = await self.get_sources() if self.supports(Feature.SOURCE) else ()
        presets = await self.get_presets() if self.supports(Feature.EQUALIZER, version=3) else ()
        return SpeakerSettings(
            sources=sources,
            source=await self.get_source() if sources else None,
            presets=presets,
            preset=(await self.get_eq()).preset if presets else None,
            adaptive_eq=await self.get_adaptive_eq()
            if self.supports(Feature.ADAPTIVE_EQ)
            else None,
            sounds=await self.get_sounds() if self.supports(Feature.SOUNDS) else None,
            auto_sleep=await self.get_auto_sleep() if self.supports(Feature.AUTO_SLEEP) else None,
            volume=await self.get_volume() if self.supports(Feature.VOLUME, version=2) else None,
        )

    async def get_sources(self) -> tuple[Source, ...]:
        """List inputs supported by the speaker."""
        mask = _byte(await self._request(Feature.SOURCE))
        return tuple(source for source in Source if mask & (1 << source))

    async def get_source(self) -> Source:
        """Read the selected input, including when no audio is playing."""
        value = _byte(await self._request(Feature.SOURCE, 1))
        try:
            return Source(value)
        except ValueError as err:
            raise ProtocolError("Unknown input") from err

    async def set_source(self, source: Source) -> None:
        """Select an advertised input and confirm the new state."""
        if not isinstance(source, Source) or source not in await self.get_sources():
            raise UnsupportedFeatureError("Input is unavailable")
        await self._request(Feature.SOURCE, 2, bytes([source]))
        if await self.get_source() != source:
            raise ProtocolError("Speaker did not select the requested input")

    async def get_battery(self) -> Battery:
        """Read cell and display percentages. Full on external power counts as charging."""
        data = await self._request(Feature.BATTERY)
        if len(data) < 3 or max(data[:2]) > 100:
            raise ProtocolError("Invalid battery status")
        return Battery(data[1], data[0], data[2] in (1, 2, 3))

    async def get_firmware(self) -> str:
        """Read the same revision bytes as the BLE firmware characteristic."""
        data = await self._request(Feature.DEVICE_INFO, 1)
        if len(data) != 4:
            raise ProtocolError("Invalid firmware revision")
        return ".".join(map(str, data))

    async def get_name(self) -> str:
        """Read the user-assigned speaker name."""
        data = await self._request(Feature.NAME)
        if len(data) < 2 or data[1] != len(data) - 2:
            raise ProtocolError("Invalid name length")
        return data[2:].decode(errors="replace")

    async def set_name(self, name: str) -> None:
        """Rename the speaker within its reported UTF-8 byte limit."""
        encoded = name.encode()
        limit = _byte(await self._request(Feature.NAME, 3))
        if not name.strip() or "\x00" in name or len(encoded) > limit:
            raise ValueError(f"Expected a nonempty name of at most {limit} UTF-8 bytes")
        await self._request(Feature.NAME, 1, bytes([len(encoded)]) + encoded)
        if await self.get_name() != name:
            raise ProtocolError("Speaker did not accept the name")

    async def get_remote_wake(self) -> bool:
        """Read whether Bluetooth remote power is enabled."""
        return _flag(await self._request(Feature.REMOTE_WAKE, version=2))

    async def get_sounds(self) -> bool:
        """Read the setting for speaker sound effects."""
        return _flag(await self._request(Feature.SOUNDS, 3))

    async def get_auto_sleep(self) -> int:
        """Return the inactivity timer in minutes."""
        return _byte(await self._request(Feature.AUTO_SLEEP))

    async def get_adaptive_eq(self) -> bool:
        """Read the Adaptive EQ setting."""
        return _flag(await self._request(Feature.ADAPTIVE_EQ))

    async def get_volume(self) -> int:
        """Return the native volume step."""
        if not isinstance(self._session, Session):
            return await self._session.get_volume()
        data = await self._request(Feature.VOLUME)
        if not data or data[0] > 31:
            raise ProtocolError("Invalid volume level")
        return data[0]

    async def get_alarm_status(self) -> int:
        """Read the alarm status code (zero for off), without exposing host details."""
        data = await self._request(Feature.ALARM)
        if len(data) < 5:
            raise ProtocolError("Incomplete alarm status")
        return data[0]

    async def is_broadcasting(self) -> bool:
        """Check the PartyUp broadcast bit without joining or starting a group."""
        data = await self._request(Feature.PARTY_UP, 1)
        if len(data) != 2:
            raise ProtocolError("Invalid PartyUp state")
        return bool(data[0] & 2)

    async def get_eq(self) -> Equalizer:
        """Read the current preset and the five-band profile."""
        data = await self._request(Feature.EQUALIZER)
        if len(data) != 6:
            raise ProtocolError("Invalid EQ profile")
        # A newer firmware may have an active mode absent from our preset enum.
        mode = Preset(data[0]) if data[0] in Preset else None
        return Equalizer(mode, struct.unpack("5b", data[1:]))

    async def get_presets(self) -> tuple[Preset, ...]:
        """List recognized EQ presets in the order reported by this device."""
        data = await self._request(Feature.EQUALIZER, 2, version=3)
        if not data or data[0] != len(data) - 1:
            raise ProtocolError("Invalid EQ mode count")
        return tuple(Preset(value) for value in data[1:] if value in Preset)

    async def set_auto_sleep(self, minutes: int) -> None:
        """Set and verify the inactivity timer, in whole minutes."""
        await self._request(Feature.AUTO_SLEEP, 1, _setting(minutes, 255))
        if await self.get_auto_sleep() != minutes:
            raise ProtocolError("Speaker did not accept the sleep timer")

    async def set_adaptive_eq(self, enabled: bool) -> None:
        """Enable or disable Adaptive EQ, and verify the result."""
        await self._request(Feature.ADAPTIVE_EQ, 1, _switch(enabled))
        if await self.get_adaptive_eq() != enabled:
            raise ProtocolError("Speaker did not accept Adaptive EQ")

    async def set_sounds(self, enabled: bool) -> None:
        """Set and verify sound effects without requesting playback."""
        await self._request(Feature.SOUNDS, 2, _switch(enabled))
        if await self.get_sounds() != enabled:
            raise ProtocolError("Speaker did not accept sound effects")

    async def set_volume(self, level: int) -> None:
        """Set a native volume step and verify the result."""
        if not isinstance(self._session, Session):
            await self._session.set_volume(level)
            return
        await self._request(Feature.VOLUME, 1, _setting(level, 31), version=2)
        if await self.get_volume() != level:
            raise ProtocolError("Speaker did not accept the volume")

    async def set_eq(self, preset: Preset, bands: tuple[int, ...] | None = None) -> None:
        """Select a preset, retaining the custom profile unless explicitly replaced."""
        if bands is not None and (
            preset != Preset.CUSTOM
            or len(bands) != 5
            or any(type(band) is not int or not -128 <= band <= 127 for band in bands)
        ):
            raise ValueError("Only a custom EQ can specify five signed bytes")
        if not isinstance(preset, Preset) or preset not in await self.get_presets():
            raise UnsupportedFeatureError("EQ preset is unavailable")
        profile = bands if bands is not None else (await self.get_eq()).bands
        await self._request(Feature.EQUALIZER, 1, struct.pack("B5b", preset, *profile))
        actual = await self.get_eq()
        if actual.preset != preset or (bands is not None and actual.bands != bands):
            raise ProtocolError("Speaker did not accept the EQ profile")
