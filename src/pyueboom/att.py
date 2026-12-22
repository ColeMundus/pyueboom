"""A minimal asyncio ATT client over a raw Linux L2CAP LE socket.

Why this exists: UE BOOM speakers are dual-mode (classic + LE) devices that are
paired over classic Bluetooth for audio but refuse LE bonding. BlueZ (at least
up to 5.7x) then always picks the classic bearer for ``Device1.Connect``, so
bleak on a local BlueZ adapter fails with ``br-connection-profile-unavailable``.
Opening the LE ATT fixed channel directly, as ``gatttool`` does, side-steps the
bearer selection. Only the handful of ATT operations this library needs are
implemented.
"""

from __future__ import annotations

import asyncio
import socket
import struct
import uuid as uuid_mod
from collections.abc import Iterator
from dataclasses import dataclass

from ._linux import connect_att
from ._linux import is_supported as is_supported
from .exceptions import AttError, CharacteristicMissingError, ProtocolError, UEBoomConnectionError

BDADDR_LE_PUBLIC = 1
BDADDR_LE_RANDOM = 2

OP_ERROR_RSP = 0x01
OP_READ_BY_TYPE_REQ = 0x08
OP_READ_BY_TYPE_RSP = 0x09
OP_READ_REQ = 0x0A
OP_READ_RSP = 0x0B
OP_WRITE_REQ = 0x12
OP_WRITE_RSP = 0x13
OP_HANDLE_VALUE_NTF = 0x1B
OP_HANDLE_VALUE_IND = 0x1D
OP_HANDLE_VALUE_CFM = 0x1E

ERR_ATTRIBUTE_NOT_FOUND = 0x0A
CHARACTERISTIC_DECLARATION = 0x2803


@dataclass(frozen=True, slots=True)
class Characteristic:
    """A characteristic declaration found during discovery."""

    handle: int
    properties: int
    value_handle: int
    uuid: str


def uuid_from_le_bytes(data: bytes) -> str:
    """Convert a 16- or 128-bit little-endian ATT UUID to its string form."""
    if len(data) == 2:
        return f"0000{struct.unpack('<H', data)[0]:04x}-0000-1000-8000-00805f9b34fb"
    if len(data) == 16:
        return str(uuid_mod.UUID(bytes=data[::-1]))
    raise ValueError(f"Bad UUID length {len(data)}")


def parse_error_response(pdu: bytes) -> AttError:
    """Decode an ATT Error Response PDU."""
    if len(pdu) != 5 or pdu[0] != OP_ERROR_RSP:
        raise ProtocolError("Invalid ATT error response")
    opcode, handle, code = struct.unpack("<BHB", pdu[1:5])
    return AttError(opcode, handle, code)


def parse_characteristic_declarations(pdu: bytes) -> Iterator[Characteristic]:
    """Decode a Read By Type Response holding characteristic declarations."""
    if len(pdu) < 2 or pdu[0] != OP_READ_BY_TYPE_RSP:
        raise ProtocolError("Invalid ATT discovery response")
    length = pdu[1]
    if length not in (7, 21) or len(pdu) == 2 or (len(pdu) - 2) % length:
        raise ProtocolError("Invalid ATT characteristic list")
    for i in range(2, len(pdu) - length + 1, length):
        entry = pdu[i : i + length]
        handle, props, value_handle = struct.unpack("<HBH", entry[:5])
        yield Characteristic(handle, props, value_handle, uuid_from_le_bytes(entry[5:]))


class AttClient:
    """Connect to a peripheral's LE ATT channel and issue simple requests."""

    def __init__(
        self,
        address: str,
        *,
        adapter_address: str | None = None,
        random_address: bool = False,
        timeout: float = 10.0,
    ) -> None:
        self.address = address
        self.adapter_address = adapter_address
        self.addr_type = BDADDR_LE_RANDOM if random_address else BDADDR_LE_PUBLIC
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._lock = asyncio.Lock()
        self._chars: dict[str, Characteristic] | None = None

    async def __aenter__(self) -> AttClient:
        await self.connect()
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.close()

    async def connect(self) -> None:
        """Open the ATT channel."""
        self._sock = await connect_att(
            self.address, self.adapter_address, self.addr_type, self.timeout
        )

    def close(self) -> None:
        """Close the ATT channel."""
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    async def request(self, pdu: bytes) -> bytes:
        """Send a request PDU and return the response PDU."""
        if self._sock is None:
            raise UEBoomConnectionError("Not connected")
        loop = asyncio.get_running_loop()
        async with self._lock:
            try:
                async with asyncio.timeout(self.timeout):
                    await loop.sock_sendall(self._sock, pdu)
                    while True:
                        rsp = await loop.sock_recv(self._sock, 517)
                        if not rsp:
                            raise UEBoomConnectionError("Connection closed")
                        if rsp[0] == OP_HANDLE_VALUE_IND:
                            await loop.sock_sendall(self._sock, bytes([OP_HANDLE_VALUE_CFM]))
                            continue
                        if rsp[0] == OP_HANDLE_VALUE_NTF:
                            continue
                        break
            except (OSError, TimeoutError) as ex:
                self.close()
                raise UEBoomConnectionError(f"ATT request failed: {ex}") from ex
        if rsp[0] == OP_ERROR_RSP:
            raise parse_error_response(rsp)
        return rsp

    async def characteristics(self) -> dict[str, Characteristic]:
        """Discover all characteristic declarations, keyed by UUID."""
        if self._chars is not None:
            return self._chars
        found: dict[str, Characteristic] = {}
        start = 0x0001
        while start <= 0xFFFF:
            pdu = struct.pack(
                "<BHHH", OP_READ_BY_TYPE_REQ, start, 0xFFFF, CHARACTERISTIC_DECLARATION
            )
            try:
                rsp = await self.request(pdu)
            except AttError as ex:
                if ex.error_code == ERR_ATTRIBUTE_NOT_FOUND:
                    break
                raise
            last = start - 1
            for char in parse_characteristic_declarations(rsp):
                if char.handle <= last:
                    raise ProtocolError("ATT discovery did not advance")
                found.setdefault(char.uuid, char)
                last = char.handle
            start = last + 1
        self._chars = found
        return found

    async def _value_handle(self, char_uuid: str) -> int:
        chars = await self.characteristics()
        try:
            return chars[char_uuid.lower()].value_handle
        except KeyError:
            raise CharacteristicMissingError(char_uuid) from None

    async def read(self, char_uuid: str) -> bytes:
        """Read a characteristic value (first MTU-1 bytes)."""
        handle = await self._value_handle(char_uuid)
        rsp = await self.request(struct.pack("<BH", OP_READ_REQ, handle))
        if rsp[0] != OP_READ_RSP:
            raise ProtocolError("Unexpected ATT read response")
        return rsp[1:]

    async def write(self, char_uuid: str, data: bytes) -> None:
        """Write a characteristic value with a Write Request."""
        handle = await self._value_handle(char_uuid)
        rsp = await self.request(struct.pack("<BH", OP_WRITE_REQ, handle) + data)
        if rsp != bytes([OP_WRITE_RSP]):
            raise ProtocolError("Unexpected ATT write response")
