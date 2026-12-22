"""Public command-line behavior."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from pyueboom import Source, SpeakerControls, SpeakerSettings, UEBoomState
from pyueboom.__main__ import main

ADDRESS = "C0:28:8D:00:11:22"


def test_scan_filters_non_speakers(capsys) -> None:
    payload = bytes.fromhex("0425e400400100000000000028")
    nearby = {
        ADDRESS: (
            SimpleNamespace(address=ADDRESS, name="\0"),
            SimpleNamespace(manufacturer_data={3: payload}),
        ),
        "00:00:00:00:00:00": (
            SimpleNamespace(address="00:00:00:00:00:00", name="Unrelated"),
            SimpleNamespace(manufacturer_data={}),
        ),
    }
    with (
        patch("bleak.BleakScanner.discover", return_value=nearby),
        patch("sys.argv", ["pyueboom", "scan"]),
    ):
        main()
    output = capsys.readouterr().out
    assert ADDRESS in output and "HYPERBOOM" in output and "100%" in output
    assert "Unrelated" not in output and "00:00:00:00:00:00" not in output


@pytest.mark.parametrize("command", ["state", "on", "off"])
def test_no_serial_number_in_cli(command: str, capsys) -> None:
    state = UEBoomState(0x20, name="My BOOM", serial_number="private")
    with (
        patch("pyueboom.UEBoom.update", return_value=state),
        patch("pyueboom.UEBoom.power_on") as power_on,
        patch("pyueboom.UEBoom.power_off") as power_off,
        patch("sys.argv", ["pyueboom", command, ADDRESS]),
    ):
        main()
    assert power_on.await_count == (command == "on")
    assert power_off.await_count == (command == "off")
    assert "private" not in capsys.readouterr().out


def test_request_single_change_and_report_readback(capsys) -> None:
    controls = AsyncMock(spec=SpeakerControls)
    controls.get_settings.return_value = SpeakerSettings(source=Source.OPTICAL, volume=0)
    with (
        patch("pyueboom.UEBoom.controls") as connection,
        patch("sys.argv", ["pyueboom", "controls", ADDRESS, "--source", "optical"]),
    ):
        connection.return_value.__aenter__.return_value = controls
        main()
    controls.set_source.assert_awaited_once_with(Source.OPTICAL)
    controls.set_volume.assert_not_called()
    assert "optical" in capsys.readouterr().out.lower()


def test_no_volume_range_for_speaker_without_volume(capsys) -> None:
    with (
        patch("pyueboom.UEBoom.controls") as connection,
        patch("sys.argv", ["pyueboom", "controls", ADDRESS]),
    ):
        connection.return_value.__aenter__.return_value.get_settings.return_value = SpeakerSettings(
            sounds=False
        )
        main()
    assert capsys.readouterr().out.strip() == "sounds: False"
