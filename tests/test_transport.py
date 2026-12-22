"""Exercise both BLE paths without needing a Bluetooth radio."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID

import pytest

from pyueboom import CharacteristicMissingError, ProtocolError, UEBoom
from pyueboom.const import BATTERY_CHAR_UUID, POWER_CHAR_UUID, STATE_CHAR_UUID

ADDRESS = "C0:28:8D:00:11:22"
PROXY = SimpleNamespace(address=ADDRESS, name=None, details={"source": "proxy"})


async def test_proxy_state_and_confirmed_power_write() -> None:
    client = AsyncMock()
    values = {STATE_CHAR_UUID: b"\x40", BATTERY_CHAR_UUID: b"\x61", POWER_CHAR_UUID: b""}
    client.services.get_characteristic = Mock(
        side_effect=lambda key: key if key in values else None
    )
    client.read_gatt_char.side_effect = values.__getitem__
    with patch("bleak_retry_connector.establish_connection", return_value=client):
        speaker = UEBoom(PROXY)
        state = await speaker.update()
        assert state.is_on and state.audio_connected and state.battery_level == 97
        await speaker.power_off()
    client.write_gatt_char.assert_awaited_once_with(
        POWER_CHAR_UUID, bytes(6) + b"\x02", response=True
    )
    assert client.disconnect.await_count == 2


async def test_standalone_bleak_looks_up_device_by_address() -> None:
    client = AsyncMock()
    client.services.get_characteristic = Mock(return_value=None)
    with (
        patch("bleak.BleakScanner.find_device_by_address", return_value=PROXY) as find,
        patch("bleak_retry_connector.establish_connection", return_value=client),
        pytest.raises(CharacteristicMissingError),
    ):
        await UEBoom(ADDRESS, transport="bleak").power_on()
    find.assert_awaited_once()
    client.disconnect.assert_awaited_once()


async def test_raw_discovery_and_write() -> None:

    # An indication and a notification can precede a response on the ATT channel.
    results = [
        b"\x1d",
        b"\x1b",
        bytes.fromhex("09150200080300") + UUID(POWER_CHAR_UUID).bytes[::-1],
        bytes.fromhex("010803000a"),
        b"\x13",
    ]
    sock = Mock()
    loop = asyncio.get_running_loop()
    with (
        patch("pyueboom.att.connect_att", return_value=sock),
        patch.object(loop, "sock_sendall") as send,
        patch.object(loop, "sock_recv", side_effect=results),
    ):
        await UEBoom(ADDRESS, transport="raw").power_on()
    assert send.await_args_list[1].args[1] == b"\x1e"
    assert send.await_args.args[1] == bytes.fromhex("12030000000000000001")
    sock.close.assert_called_once()


@pytest.mark.parametrize("response", ["0900", "09070200", "0108", "1300"])
async def test_malformed_att_does_not_claim_success(response: str) -> None:
    loop = asyncio.get_running_loop()
    with (
        patch("pyueboom.att.connect_att", return_value=Mock()),
        patch.object(loop, "sock_sendall"),
        patch.object(loop, "sock_recv", return_value=bytes.fromhex(response)),
        pytest.raises(ProtocolError),
    ):
        await UEBoom(ADDRESS, transport="raw").power_on()
