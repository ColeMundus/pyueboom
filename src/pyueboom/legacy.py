"""Legacy Centurion serial controls for MINI BOOM, ROLL and older BOOM speakers."""

from __future__ import annotations

import asyncio
from enum import IntEnum

from .controls import Battery, SpeakerSettings
from .exceptions import CommandError, ProtocolError, UnsupportedFeatureError
from .protocol import SerialStream


class LegacyPreset(IntEnum):
    """Older speakers use a different preset numbering scheme."""

    OUT_LOUD = 0
    VOCAL = 1
    INTIMATE = 2
    BASS_BOOST = 3
    CUSTOM = 4


class LegacyControls:
    """Use a connected Classic serial stream. Set mini=True for MINI BOOM."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        *,
        mini: bool = False,
        timeout: float = 5,
    ) -> None:
        self._stream = SerialStream(reader, writer, timeout)
        self._mini = mini
        self._steps: int | None = 16 if mini else None

    async def identify(self) -> bool:
        """The BOOM app waits 300 ms for legacy identification before trying Centurion++."""
        try:
            async with asyncio.timeout(0.3) as probe:
                identity = await self._request(0x0006, probe=probe)
        except TimeoutError:
            return False
        if not identity.rstrip(b"\0"):
            raise ProtocolError("Empty legacy device ID")
        return True

    async def _request(
        self, command: int, value: int | None = None, *, probe: asyncio.Timeout | None = None
    ) -> bytes:
        # All supported query IDs have their response at the following ID.
        request = command.to_bytes(2)
        payload = request if value is None else request + bytes([value])
        reader, writer = self._stream.reader, self._stream.writer
        async with self._stream.transaction():
            writer.write(bytes([len(payload)]) + payload)
            await writer.drain()
            while True:
                size = (await reader.readexactly(1))[0]
                if probe is not None:
                    # Only silence permits fallback. Finish any partial response normally.
                    probe.reschedule(None)
                if size < 2:
                    raise ProtocolError("Short legacy message")
                packet = await reader.readexactly(size)
                reply = int.from_bytes(packet[:2])
                if reply == 0:
                    if size != 5 or packet[2:4] != request:
                        continue
                    if packet[4] == 1:
                        raise UnsupportedFeatureError(f"Unsupported command {command:#06x}")
                    if packet[4]:
                        raise CommandError(command, 0, packet[4])
                    if value is not None:
                        return b""
                    continue
                # Responses and asynchronous notifications both require an ACK.
                writer.write(b"\x05\0\0" + packet[:2] + b"\0")
                await writer.drain()
                if value is None and reply == command + 1:
                    return packet[2:]

    async def get_name(self) -> str:
        """Read the UTF-8 Bluetooth name."""
        return (await self._request(0x016D)).rstrip(b"\0").decode(errors="replace")

    async def get_firmware(self) -> str:
        """Read the firmware revision."""
        data = await self._request(0x0003)
        if len(data) not in (3, 4):
            raise ProtocolError("Invalid legacy firmware revision")
        return ".".join(map(str, data))

    async def get_battery(self) -> Battery:
        """Read the percentage and model-specific charging flags."""
        data = await self._request(0x0175)
        if len(data) < 6 or data[4] > 100:
            raise ProtocolError("Invalid legacy battery status")
        charging = data[5] & (0x01 if self._mini else 0x07)
        return Battery(data[4], data[4], bool(charging))

    async def get_volume(self) -> int:
        """Try 32 steps, falling back only on an explicit unsupported response."""
        steps = self._steps or 32
        if steps == 32:
            try:
                data = await self._request(0x018E)
            except UnsupportedFeatureError:
                steps = 16
        if steps == 16:
            data = await self._request(0x0191)
        if len(data) != 1 or data[0] >= steps:
            if not self._mini:
                self._steps = None
            raise ProtocolError("Invalid legacy volume")
        self._steps = steps
        return data[0]

    async def get_settings(self) -> SpeakerSettings:
        """Legacy firmware reports its volume scale but cannot enumerate EQ presets."""
        try:
            volume = await self.get_volume()
        except UnsupportedFeatureError:
            return SpeakerSettings()
        assert self._steps is not None
        return SpeakerSettings(volume=volume, volume_max=self._steps - 1)

    async def set_volume(self, level: int) -> None:
        """Write and verify a native volume step on the negotiated scale."""
        if self._steps is None:
            await self.get_volume()
        if type(level) is not int or not 0 <= level < (self._steps or 0):
            raise ValueError("Volume exceeds the speaker's native scale")
        await self._request(0x018D if self._steps == 32 else 0x0190, level)
        if await self.get_volume() != level:
            raise ProtocolError("Speaker did not accept the volume")

    async def get_eq(self) -> LegacyPreset:
        """Read the older, single-byte EQ preset."""
        data = await self._request(0x0177)
        if len(data) != 1 or data[0] not in LegacyPreset:
            raise ProtocolError("Invalid legacy preset")
        return LegacyPreset(data[0])

    async def set_eq(self, preset: LegacyPreset) -> None:
        """Select a legacy EQ preset, with the three-mode limit for MINI BOOM."""
        if not isinstance(preset, LegacyPreset) or (self._mini and preset > LegacyPreset.INTIMATE):
            raise ValueError("Invalid legacy preset")
        await self._request(0x0179, preset)
        if await self.get_eq() != preset:
            raise ProtocolError("Speaker did not accept the EQ preset")
