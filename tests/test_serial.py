"""Exercise a control session over real asyncio streams."""

from __future__ import annotations

import socket
from unittest.mock import patch

import pytest

from pyueboom import Source, UEBoom, UEBoomConnectionError

ADDRESS = "C0:28:8D:00:11:22"
ADAPTER = "00:1A:7D:00:33:44"


async def test_controls_on_a_paired_adapter() -> None:
    # An alternate feature table puts source at index 2 rather than index 13.
    client, peer = socket.socketpair()
    with peer, patch("pyueboom.device.connect_rfcomm", return_value=client) as connect:
        peer.sendall(
            bytes.fromhex(
                "13a0060000010100010000"
                "13a004000102030000"
                "13a010000113030000000200010001020900010000"
                "13a004000214030000"
            )
        )
        boom = UEBoom(ADDRESS, adapter_address=ADAPTER)
        async with boom.controls(channel=2) as controls:
            assert await controls.get_source() is Source.OPTICAL
        connect.assert_awaited_once_with(ADDRESS, ADAPTER, 2, boom.timeout)
        assert client.fileno() == -1


async def test_rejected_socket_does_not_open_a_session() -> None:
    with (
        patch("socket.socket", side_effect=PermissionError),
        pytest.raises(UEBoomConnectionError),
    ):
        async with UEBoom(ADDRESS).controls():
            pytest.fail("Should not reach discovery")
