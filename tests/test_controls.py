"""Replay anonymized HYPERBOOM 1.2.0.67 serial traffic against the public API."""

from __future__ import annotations

import asyncio
from unittest.mock import Mock

import pytest

from pyueboom import (
    CommandError,
    Feature,
    Preset,
    ProtocolError,
    Source,
    SpeakerControls,
    UEBoomConnectionError,
    UnsupportedFeatureError,
)

# The feature table spans two packets. Values are big-endian ID, flags and version.
TABLE = (
    "13a0060000010100010000"  # feature set at index 1
    "13a004000102150000"  # 21 features
    "13a03d010113150000000200010001010400030002200101000002010100020108000202000003"
    "010900030201000303040001020400010205000102090001020000"
    "13a01c020600010303000401060003020a000102070001020b0002020c00010000"
)


def stream(replies: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    reader = asyncio.StreamReader()
    reader.feed_data(bytes.fromhex(replies))
    reader.feed_eof()
    return reader, Mock(spec=asyncio.StreamWriter)


async def test_discover_sources_and_read_selected_input() -> None:
    reader, writer = stream(TABLE + "13a004000d1400000013a004000d050f0000")
    controls = await SpeakerControls.discover(reader, writer)
    assert Feature.SOURCE in controls.features
    assert await controls.get_source() is Source.BLUETOOTH_1
    assert writer.write.call_args.args[0] == bytes.fromhex("13a003000d14696f")
    assert await controls.get_sources() == (
        Source.BLUETOOTH_1,
        Source.BLUETOOTH_2,
        Source.AUX,
        Source.OPTICAL,
    )


async def test_select_input_ignores_source_notification_until_readback() -> None:
    controls = await SpeakerControls.discover(
        *stream(TABLE + "13a004000d040f000013a003000d25000013a005000d000302000013a004000d16030000")
    )
    await controls.set_source(Source.OPTICAL)


async def test_input_write_ack_without_change_is_not_success() -> None:

    controls = await SpeakerControls.discover(
        *stream(TABLE + "13a004000d040f000013a003000d25000013a004000d16000000")
    )
    with pytest.raises(ProtocolError, match="input"):
        await controls.set_source(Source.AUX)


async def test_speaker_settings() -> None:
    controls = await SpeakerControls.discover(
        *stream(
            TABLE + "13a0060002046164030000"
            "13a00500070500000000"
            "13a00b00130601020000000000000000"
            "13a0040006070f0000"
            "13a004000838010000"
            "13a007000419010200430000"
            "13a00e00050a30094859504552424f4f4d0000"
            "13a00a000e0b000000000000000000"
            "13a00400100c010000"
        )
    )
    battery = await controls.get_battery()
    assert (battery.level, battery.raw_level, battery.is_charging) == (100, 97, True)
    assert await controls.get_volume() == 0
    assert await controls.get_adaptive_eq() is True
    assert await controls.get_auto_sleep() == 15
    assert await controls.get_sounds() is True
    assert await controls.get_firmware() == "1.2.0.67"
    assert await controls.get_name() == "HYPERBOOM"
    assert await controls.get_alarm_status() == 0
    assert await controls.get_remote_wake() is True


async def test_eq_and_party_up() -> None:

    controls = await SpeakerControls.discover(
        *stream(
            TABLE + "13a00900090403ff000100fc0000"
            "13a00b00092507030405060708640000"
            "13a005000b1600000000"
        )
    )
    eq = await controls.get_eq()
    assert eq.preset is Preset.STANDARD
    assert eq.bands == (-1, 0, 1, 0, -4)
    assert await controls.get_presets() == (
        Preset.STANDARD,
        Preset.CUSTOM,
        Preset.BASS_BOOST,
        Preset.OUTDOOR,
        Preset.GAME_CINEMA,
        Preset.PODCAST,
    )
    assert not await controls.is_broadcasting()


async def test_confirm_settings_changes() -> None:
    controls = await SpeakerControls.discover(
        *stream(
            TABLE + "13a0030013140000"
            "13a004001305000000"
            "13a0030006160000"
            "13a0040006071e0000"
            "13a0030008280000"
            "13a004000839010000"
            "13a00300071a0000"
            "13a00500070b00000000"
        )
    )
    await controls.set_adaptive_eq(False)
    await controls.set_auto_sleep(30)
    await controls.set_sounds(True)
    await controls.set_volume(0)


@pytest.mark.parametrize("value", [-1, 32, 200, True, 1.1])
async def test_no_write_for_invalid_volume(value) -> None:
    reader, writer = stream(TABLE)
    controls = await SpeakerControls.discover(reader, writer)
    with pytest.raises(ValueError):
        await controls.set_volume(value)
    assert writer.write.call_count == 3


async def test_eq_preset_preserves_custom_bands() -> None:

    reader, writer = stream(
        TABLE + "13a0060009240204050000"
        "13a00900090504ff000001000000"
        "13a0030009160000"
        "13a00900090705ff000001000000"
    )
    controls = await SpeakerControls.discover(reader, writer)
    await controls.set_eq(Preset.BASS_BOOST)
    assert writer.write.call_args_list[-2].args[0][6:-2] == bytes.fromhex("05ff00000100")


async def test_no_change_for_unknown_presets_and_bad_profiles() -> None:

    reader, writer = stream(TABLE + "13a0060009240203040000")
    controls = await SpeakerControls.discover(reader, writer)
    with pytest.raises(ValueError):
        await controls.set_eq(Preset.CUSTOM, (-129, 0, 0, 0, 0))
    with pytest.raises(UnsupportedFeatureError):
        await controls.set_eq(Preset.GAME_CINEMA)
    assert writer.write.call_count == 4


async def test_error_reply_does_not_desynchronize_next_command() -> None:
    controls = await SpeakerControls.discover(
        *stream(TABLE + "13a00500ff0d140b000013a004000d15010000")
    )
    with pytest.raises(CommandError) as error:
        await controls.get_source()
    assert error.value.code == 0x0B
    assert await controls.get_source() == Source.BLUETOOTH_2


@pytest.mark.parametrize(
    "reply",
    [
        "13a000",
        "13a004020d14030000",  # out-of-order fragment
        "13a004000d14032143",  # corrupt, nonzero checksum
        "13a003000d140000",  # missing source
        "13a004000d14ff0000",  # unknown source code
    ],
)
async def test_corrupt_or_unknown_source_fails_closed(reply: str) -> None:
    controls = await SpeakerControls.discover(*stream(TABLE + reply))
    with pytest.raises(ProtocolError):
        await controls.get_source()


async def test_absent_feature_and_old_versions_never_get_written() -> None:
    reader, writer = stream(
        "13a006000001010001000013a00400010203000013a010000113030000000200010001020000010000"
    )
    controls = await SpeakerControls.discover(reader, writer)
    assert controls.features == {Feature.VOLUME}
    assert not controls.supports(Feature.VOLUME, version=2)
    with pytest.raises(UnsupportedFeatureError):
        await controls.set_source(Source.AUX)
    with pytest.raises(UnsupportedFeatureError):
        await controls.set_volume(0)
    assert writer.write.call_count == 3


async def test_truncated_frame_stops_session() -> None:
    reader, writer = stream(TABLE + "13a004000d")
    controls = await SpeakerControls.discover(reader, writer)
    with pytest.raises(UEBoomConnectionError):
        await controls.get_source()
    with pytest.raises(UEBoomConnectionError):
        await controls.get_source()
    assert writer.write.call_count == 4


async def test_cancelled_response_cannot_be_reused() -> None:
    reader = asyncio.StreamReader()
    reader.feed_data(bytes.fromhex(TABLE))
    writer = Mock(spec=asyncio.StreamWriter)
    controls = await SpeakerControls.discover(reader, writer)
    task = asyncio.create_task(controls.get_source())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(UEBoomConnectionError):
        await controls.get_source()
    assert writer.write.call_count == 4


async def test_discovery_deadline() -> None:
    with pytest.raises(UEBoomConnectionError):
        await SpeakerControls.discover(
            asyncio.StreamReader(), Mock(spec=asyncio.StreamWriter), timeout=0
        )


@pytest.mark.parametrize(
    "page",
    [
        "13a004000113000000",  # no progress
        "13a00c0001130200000002000000010000",  # duplicate root
        "13a00c0001130200000002020000010000",  # no feature set
    ],
)
async def test_reject_incomplete_or_ambiguous_table(page: str) -> None:
    with pytest.raises(ProtocolError):
        await SpeakerControls.discover(*stream("13a006000001010001000013a004000102020000" + page))


async def test_read_only_settings_for_advertised_controls() -> None:
    controls = await SpeakerControls.discover(
        *stream(
            "13a0060000010100010000"
            "13a004000102030000"
            "13a010000113030000000200010001020900010000"
            "13a004000204030000"
            "13a004000215010000"
        )
    )
    settings = await controls.get_settings()
    assert settings.sources == (Source.BLUETOOTH_1, Source.BLUETOOTH_2)
    assert settings.source == Source.BLUETOOTH_2
    assert settings.presets == ()
    assert settings.sounds is settings.volume is settings.adaptive_eq is None


async def test_set_name_respects_utf8_length_and_readback() -> None:
    reader, writer = stream(
        TABLE + "13a00400053403000013a00400053503000013a003000516000013a008000507030355c3890000"
    )
    controls = await SpeakerControls.discover(reader, writer)
    with pytest.raises(ValueError):
        await controls.set_name("UÉ!")
    await controls.set_name("UÉ")
    assert writer.write.call_args_list[-2].args[0][6:-2] == bytes.fromhex("0355c389")


async def test_unknown_active_eq_does_not_hide_other_settings() -> None:
    controls = await SpeakerControls.discover(
        *stream(
            "13a0060000010100010000"
            "13a004000102040000"
            "13a01400011304000000020001000102010003020000030000"
            "13a0060002240203640000"
            "13a0090002056400000000000000"
            "13a00500030600000000"
        )
    )
    settings = await controls.get_settings()
    assert settings.preset is None
    assert settings.presets == (Preset.STANDARD,)
    assert settings.volume == 0


async def test_custom_profile_roundtrips_signed_bands() -> None:
    reader, writer = stream(
        TABLE + "13a0050009240104000013a003000915000013a00900090604fefe0001020000"
    )
    controls = await SpeakerControls.discover(reader, writer)
    await controls.set_eq(Preset.CUSTOM, (-2, -2, 0, 1, 2))
    assert writer.write.call_args_list[-2].args[0][6:-2] == bytes.fromhex("04fefe000102")
