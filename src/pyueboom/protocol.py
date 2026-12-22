"""Centurion++ messages over a paired Bluetooth serial stream."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from .exceptions import CommandError, ProtocolError, UEBoomConnectionError


def _checksum(data: bytes) -> bytes:
    """CRC-16/MCRF4XX, least significant byte first."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8408 if crc & 1 else 0)
    return crc.to_bytes(2, "little")


class SerialStream:
    """Allow one request in flight. An interrupted frame invalidates the session."""

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, timeout: float
    ) -> None:
        self.reader = reader
        self.writer = writer
        self.timeout = timeout
        self._lock = asyncio.Lock()
        self._failed = False

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        """Bound the entire exchange including notifications and fragmented replies."""
        async with self._lock:
            if self._failed:
                raise UEBoomConnectionError("Serial session needs reconnecting")
            try:
                async with asyncio.timeout(self.timeout):
                    yield
            except (asyncio.CancelledError, ProtocolError):
                self._failed = True
                raise
            except (OSError, asyncio.IncompleteReadError) as err:
                self._failed = True
                raise UEBoomConnectionError("Speaker serial request failed") from err


class Session(SerialStream):
    """Correlate Centurion++ replies, ignoring asynchronous events."""

    _sequence = 0

    async def _receive(self) -> bytes:
        message = bytearray()
        for fragment in range(128):
            header = await self.reader.readexactly(3)
            size = int.from_bytes(header[1:]) & 0xFFF
            if header[0] != 0x13 or header[1] & 0xF0 != 0xA0 or not 1 <= size <= 61:
                raise ProtocolError("Invalid serial frame header")
            body = await self.reader.readexactly(size)
            trailer = await self.reader.readexactly(2)
            # HYPERBOOM 1.2.0.67 sends two zero bytes in place of a reply CRC.
            if trailer != b"\0\0" and trailer != _checksum(header + body):
                raise ProtocolError("Invalid serial frame checksum")
            if body[0] >> 1 != fragment:
                raise ProtocolError("Out-of-order fragment")
            message.extend(body[1:])
            if not body[0] & 1:
                return bytes(message)
        raise ProtocolError("Unterminated serial message")

    async def request(self, index: int, function: int, data: bytes = b"") -> bytes:
        """Send one short command. Apply one deadline to all fragments and events."""
        if len(data) > 58:
            raise ValueError("Command exceeds the single-frame payload limit")
        async with self.transaction():
            self._sequence = self._sequence % 15 + 1  # zero is reserved for events
            tag = bytes((index, function << 4 | self._sequence))
            packet = bytes((0x13, 0xA0, len(data) + 3, 0)) + tag + data
            self.writer.write(packet + _checksum(packet))
            await self.writer.drain()
            while True:
                reply = await self._receive()
                if len(reply) < 2:
                    raise ProtocolError("Incomplete speaker reply")
                if reply.startswith(tag):
                    return reply[2:]
                if reply.startswith(b"\xff" + tag):
                    if len(reply) != 4:
                        raise ProtocolError("Incomplete speaker error")
                    raise CommandError(index, function, reply[3])
