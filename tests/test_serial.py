"""Exercise a control session over real asyncio streams."""

from __future__ import annotations

import asyncio
import socket
from unittest.mock import patch

import pytest

from pyueboom import (
    ProtocolError,
    Source,
    SpeakerSettings,
    UEBoom,
    UEBoomConnectionError,
    UnsupportedFeatureError,
)

ADDRESS = "C0:28:8D:00:11:22"
ADAPTER = "00:1A:7D:00:33:44"


async def test_controls_on_a_paired_adapter() -> None:
    # An alternate feature table puts source at index 2 rather than index 13.
    client, peer = socket.socketpair()
    reader, writer = await asyncio.open_connection(sock=peer)

    async def respond() -> None:
        # No response to legacy identification. Only reply to feature discovery.
        assert await reader.readexactly(3) == bytes.fromhex("020006")
        assert (await reader.readexactly(10))[:2] == bytes.fromhex("13a0")
        writer.write(
            bytes.fromhex(
                "13a0060000010100010000"
                "13a004000102030000"
                "13a010000113030000000200010001020900010000"
                "13a004000214030000"
            )
        )

    with patch("pyueboom.device.connect_rfcomm", return_value=client) as connect:
        response = asyncio.create_task(respond())
        boom = UEBoom(ADDRESS, adapter_address=ADAPTER)
        async with boom.controls(channel=2) as controls:
            assert await controls.get_source() is Source.OPTICAL
        await response
        writer.close()
        await writer.wait_closed()
        connect.assert_awaited_once_with(ADDRESS, ADAPTER, 2, boom.timeout)
        assert client.fileno() == -1


async def test_identified_legacy_speaker_uses_its_own_volume_scale() -> None:
    client, peer = socket.socketpair()
    with peer, patch("pyueboom.device.connect_rfcomm", return_value=client):
        peer.sendall(bytes.fromhex("06000754455354 050000018e01 03019203 050000019000 03019200"))
        async with UEBoom(ADDRESS).controls() as controls:
            assert await controls.get_settings() == SpeakerSettings(volume=3, volume_max=15)
            with pytest.raises(UnsupportedFeatureError):
                await controls.set_sounds(True)
            with pytest.raises(ValueError):
                await controls.set_volume(16)
            await controls.set_volume(0)
        assert peer.recv(128) == bytes.fromhex(
            "020006 050000000700 02018e 020191 050000019200 03019000 020191 050000019200"
        )


async def test_corrupt_identity_does_not_trigger_protocol_fallback() -> None:
    client, peer = socket.socketpair()
    with peer, patch("pyueboom.device.connect_rfcomm", return_value=client):
        peer.sendall(b"\x01")
        with pytest.raises(ProtocolError):
            async with UEBoom(ADDRESS).controls():
                pytest.fail("Invalid response")
        assert peer.recv(128) == bytes.fromhex("020006")


async def test_rejected_socket_does_not_open_a_session() -> None:
    with (
        patch("socket.socket", side_effect=PermissionError),
        pytest.raises(UEBoomConnectionError),
    ):
        async with UEBoom(ADDRESS).controls():
            pytest.fail("Should not reach discovery")
