"""Nonblocking Linux Bluetooth sockets for local adapters."""

from __future__ import annotations

import asyncio
import ctypes
import errno
import socket
import struct
import sys

from .const import ZERO_MAC
from .exceptions import UEBoomConnectionError

# The Linux socket ABI is available even on Python builds without BlueZ headers.
_AF_BLUETOOTH = getattr(socket, "AF_BLUETOOTH", 31)
_BTPROTO_L2CAP = 0
_BTPROTO_RFCOMM = 3
_ATT_CID = 4


def is_supported() -> bool:
    """Raw sockets require Linux. Kernel and adapter errors surface on connect."""
    return sys.platform.startswith("linux")


def _address(mac: str) -> bytes:
    return bytes.fromhex(mac.replace(":", ""))[::-1]


async def connect_att(
    address: str, adapter: str | None, address_type: int, timeout: float
) -> socket.socket:
    """Open the LE fixed ATT channel using Linux sockaddr_l2."""

    def endpoint(mac: str, kind: int) -> bytes:
        return struct.pack("=HH6s", _AF_BLUETOOTH, 0, _address(mac)) + struct.pack(
            "<HBx", _ATT_CID, kind
        )

    return await _connect(
        socket.SOCK_SEQPACKET,
        _BTPROTO_L2CAP,
        endpoint(adapter or ZERO_MAC, 1),
        endpoint(address, address_type),
        timeout,
    )


async def connect_rfcomm(
    address: str, adapter: str | None, channel: int, timeout: float
) -> socket.socket:
    """Open a paired serial channel using Linux sockaddr_rc."""
    if not 1 <= channel <= 30:
        raise ValueError("RFCOMM channel must be between 1 and 30")

    def endpoint(mac: str, port: int) -> bytes:
        return struct.pack("=H6sBx", _AF_BLUETOOTH, _address(mac), port)

    return await _connect(
        socket.SOCK_STREAM,
        _BTPROTO_RFCOMM,
        endpoint(adapter or ZERO_MAC, 0),
        endpoint(address, channel),
        timeout,
    )


async def _connect(
    kind: int, protocol: int, local: bytes, remote: bytes, timeout: float
) -> socket.socket:
    if not is_supported():
        raise UEBoomConnectionError("Raw Bluetooth sockets need Linux")
    libc = ctypes.CDLL(None, use_errno=True)
    sock = None
    try:
        sock = socket.socket(_AF_BLUETOOTH, kind, protocol)
        sock.setblocking(False)
        if libc.bind(sock.fileno(), local, len(local)) != 0:
            err = ctypes.get_errno()
            raise OSError(err, f"bind: {errno.errorcode.get(err, err)}")
        if libc.connect(sock.fileno(), remote, len(remote)) != 0:
            err = ctypes.get_errno()
            if err == errno.EINPROGRESS:
                async with asyncio.timeout(timeout):
                    await _wait_writable(sock)
                err = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
            if err:
                raise OSError(err, f"connect: {errno.errorcode.get(err, err)}")
        return sock
    except (OSError, asyncio.CancelledError) as exc:
        if sock is not None:
            sock.close()
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise UEBoomConnectionError(f"Bluetooth connection failed: {exc}") from exc


async def _wait_writable(sock: socket.socket) -> None:
    loop = asyncio.get_running_loop()
    future: asyncio.Future[None] = loop.create_future()

    def ready() -> None:
        if not future.done():
            future.set_result(None)

    loop.add_writer(sock.fileno(), ready)
    try:
        await future
    finally:
        loop.remove_writer(sock.fileno())
