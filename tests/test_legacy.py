"""Synthetic packets based on MINI BOOM, MEGABOOM and ROLL frame layouts."""

from __future__ import annotations

import asyncio
from unittest.mock import Mock

import pytest

from pyueboom import LegacyControls, LegacyPreset, ProtocolError, UEBoomConnectionError


def session(data: str, *, mini: bool = False) -> tuple[LegacyControls, list[bytes]]:
    reader = asyncio.StreamReader()
    reader.feed_data(bytes.fromhex(data))
    reader.feed_eof()
    writes: list[bytes] = []
    writer = Mock(spec=asyncio.StreamWriter)
    writer.write.side_effect = writes.append
    return LegacyControls(reader, writer, mini=mini), writes


async def test_mini_boom_info_acknowledges_each_response() -> None:
    controls, writes = session(
        "050004010203 07016e4d696e6900 080176000000005301 03017801 03019203", mini=True
    )
    assert await controls.get_firmware() == "1.2.3"
    assert writes[:2] == [bytes.fromhex("020003"), bytes.fromhex("050000000400")]
    assert await controls.get_name() == "Mini"
    battery = await controls.get_battery()
    assert battery.level == 83 and battery.is_charging
    assert await controls.get_eq() == LegacyPreset.VOCAL
    assert await controls.get_volume() == 3
    assert writes[-2] == bytes.fromhex("020191")
    with pytest.raises(ValueError):
        await controls.set_volume(16)
    with pytest.raises(ValueError):
        await controls.set_eq(LegacyPreset.BASS_BOOST)


async def test_original_scale_only_after_explicit_unsupported_command() -> None:
    controls, writes = session("050000018e01 03019203 050000019000 03019201")
    assert await controls.get_volume() == 3
    await controls.set_volume(1)
    assert writes[0:2] == [bytes.fromhex("02018e"), bytes.fromhex("020191")]
    assert writes[-3:-1] == [bytes.fromhex("03019001"), bytes.fromhex("020191")]


async def test_unknown_scale_disconnect_never_guesses_volume() -> None:
    controls, writes = session("")
    with pytest.raises(UEBoomConnectionError):
        await controls.set_volume(2)
    assert writes == [bytes.fromhex("02018e")]


async def test_32_step_volume_and_verified_preset() -> None:
    controls, writes = session("03018f1e 050000018d00 03018f12 050000017900 03017803")
    await controls.set_volume(18)
    assert bytes.fromhex("03018d12") in writes
    await controls.set_eq(LegacyPreset.BASS_BOOST)
    assert bytes.fromhex("03017903") in writes


@pytest.mark.parametrize("frame", ["01", "03018f20", "04018f0111"])
async def test_invalid_volume_reply(frame: str) -> None:
    controls, _ = session(frame)
    with pytest.raises(ProtocolError):
        await controls.get_volume()


async def test_corrupt_scale_probe_cannot_enable_a_write() -> None:
    controls, writes = session("03018f20 03018f20")
    with pytest.raises(ProtocolError):
        await controls.get_volume()
    with pytest.raises(ProtocolError):
        await controls.set_volume(31)
    assert bytes.fromhex("03018d1f") not in writes


@pytest.mark.parametrize(
    ("mini", "flags", "charging"),
    [
        (True, "04", False),
        (False, "04", True),
        (False, "80", False),
    ],
)
async def test_model_specific_charging_flags(mini: bool, flags: str, charging: bool) -> None:
    controls, _ = session(f"0801760000000053{flags}", mini=mini)
    assert (await controls.get_battery()).is_charging is charging
