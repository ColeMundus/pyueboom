from __future__ import annotations

import pytest

from pyueboom import PowerCommand, UEBoomAdvertisement, UEBoomState
from pyueboom.models import UE_SERVICE_UUID, build_power_payload, normalize_mac

# Captured from a BOOM 3 (firmware 1.1.0.24) on 2026-11-06.
ADV_ON = bytes.fromhex("011064004002000000000000c0288d00112228")
ADV_STANDBY = bytes.fromhex("011064000002001a7d003344c0288d00112228")


def test_normalize_mac() -> None:
    assert normalize_mac("c0288d001122") == "C0:28:8D:00:11:22"
    assert normalize_mac("c0-28-8d-00-11-22") == "C0:28:8D:00:11:22"
    with pytest.raises(ValueError):
        normalize_mac("nope")


def test_power_payload() -> None:
    assert build_power_payload("00:1A:7D:00:33:44", PowerCommand.ON).hex() == "001a7d00334401"
    assert build_power_payload("00:00:00:00:00:00", PowerCommand.OFF).hex() == "00000000000002"


def test_advertisement_on() -> None:
    adv = UEBoomAdvertisement.from_manufacturer_data({0x0003: ADV_ON})
    assert adv is not None
    assert adv.is_on
    assert adv.supports_serial_discovery
    assert adv.battery_level == 100
    assert adv.last_host is None
    assert adv.speaker_address == "C0:28:8D:00:11:22"


def test_advertisement_standby() -> None:
    adv = UEBoomAdvertisement.from_manufacturer_data({0x0003: ADV_STANDBY})
    assert adv is not None
    assert not adv.is_on
    assert adv.last_host == "00:1A:7D:00:33:44"


@pytest.mark.parametrize("data", [{}, {0x0003: b"\x01\x10"}, {0x004C: ADV_ON}])
def test_advertisement_ignored(data: dict[int, bytes]) -> None:
    assert UEBoomAdvertisement.from_manufacturer_data(data) is None


def test_state() -> None:
    state = UEBoomState(power_state=0x40, battery_level=55, firmware=bytes.fromhex("01010018"))
    assert state.is_on
    assert state.firmware_version == "1.1.0.24"
    assert not UEBoomState(power_state=0).is_on


@pytest.mark.parametrize(
    ("state", "on", "connected"),
    [(0x00, False, False), (0x20, True, False), (0x40, True, True), (0x60, True, True)],
)
def test_audio_connected_flag(state: int, on: bool, connected: bool) -> None:
    data = bytearray(ADV_ON)
    data[4] = state
    adv = UEBoomAdvertisement.from_manufacturer_data({0x0003: bytes(data)})
    assert adv is not None
    assert adv.is_on is on
    assert adv.audio_connected is connected
    assert UEBoomState(power_state=state).audio_connected is connected


@pytest.mark.parametrize("tail", ["28", "c0288d00112228"])
def test_hyperboom_charging_with_or_without_scan_response(tail: str) -> None:
    # HYPERBOOM 1.2.0.67. Active scanning adds the speaker address before the last byte.
    data = bytes.fromhex("0425e4004001000000000000" + tail)
    adv = UEBoomAdvertisement.from_manufacturer_data({3: data}, address="C0:28:8D:00:11:22")
    assert adv is not None
    assert adv.model == "HYPERBOOM"
    assert adv.battery_level == 100
    assert adv.is_charging is True
    assert adv.audio_connected and adv.is_on
    assert adv.speaker_address == "C0:28:8D:00:11:22"


@pytest.mark.parametrize(
    ("company", "color", "model"), [(0x103, "0106", "MEGABLAST"), (0x203, "0100", "BLAST")]
)
def test_blast_advertisements(company: int, color: str, model: str) -> None:
    # Layout of the dedicated BLAST app. The broadcaster field is not a host MAC.
    data = bytes.fromhex(color + "5302e001001a7d00334400")
    address = "C0:28:8D:00:11:22"
    assert UEBoomAdvertisement.from_manufacturer_data({company: data}, address=address) is None
    adv = UEBoomAdvertisement.from_manufacturer_data(
        {company: data}, address=address, service_uuids=["0000fe61-0000-1000-8000-00805f9b34fb"]
    )
    assert adv is not None and adv.model == model
    assert adv.audio_connected and adv.is_on
    assert adv.battery_level == 83 and adv.is_charging is None
    assert adv.last_host is None and not adv.supports_ble_power
    assert not adv.supports_serial_discovery


def test_new_variant_needs_service_and_matching_address_for_serial_discovery() -> None:
    data = {3: b"\xfe\xff" + ADV_ON[2:]}
    address = "C0:28:8D:00:11:22"
    adv = UEBoomAdvertisement.from_manufacturer_data(data, address=address)
    assert adv is not None and not adv.supports_serial_discovery
    adv = UEBoomAdvertisement.from_manufacturer_data(
        data, address=address, service_uuids=[UE_SERVICE_UUID]
    )
    assert adv is not None and adv.model is None and adv.supports_serial_discovery


def test_invalid_charge_level_and_standby_with_flags() -> None:
    data = bytes.fromhex("042cff00020100000000000028")
    adv = UEBoomAdvertisement.from_manufacturer_data({3: data}, address="C0:28:8D:00:11:22")
    assert adv is not None and not adv.is_on and adv.battery_level is None
    assert UEBoomAdvertisement.from_manufacturer_data({3: data}) is None
