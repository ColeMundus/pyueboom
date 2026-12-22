# pyueboom

Async Python controls for Ultimate Ears Bluetooth speakers. This development branch extends
[milliamp/pyueboom](https://github.com/milliamp/pyueboom) and powers the matching
[Home Assistant branch](https://github.com/ColeMundus/ha-ueboom/tree/feature/hyperboom).
It keeps the existing package name. Use a separate Python 3.12+ environment to try it.

```bash
python -m pip install https://github.com/ColeMundus/pyueboom/archive/refs/heads/feature/hyperboom.zip
python -m pyueboom scan
```

## Hardware coverage

| Speaker | Evidence | Available operations |
|---|---|---|
| HYPERBOOM 1.2.0.67 | Live BLE and paired Classic | Power, battery, charging, audio link, device info, inputs, presets, Adaptive EQ, sound effects, idle timer, volume, remote wake status, alarm status and PartyUp broadcast status |
| BOOM 3 1.1.0.24 | Upstream hardware testing | BLE power, battery, audio link and state |
| Older BOOM, MEGABOOM, ROLL, MINI BOOM | App formats and synthetic serial replies | Experimental Classic name, firmware, charge, volume and preset API. MINI BOOM uses Classic only. ROLL has evidence for BLE wake only. |
| BLAST, MEGABLAST | App formats and synthetic advertisements | Passive model, power, battery and audio link decoding only |

Other known color IDs can identify additional models. A color ID alone does not establish which
commands a speaker supports. Newer and older BOOM 3 revisions can use different serial protocols.
The HYPERBOOM tests covered volume at zero, two presets and two timer values. Renaming and custom
band writes have software tests only. No firmware installation, Magic Button configuration,
playback, account provisioning or group changes are implemented.

## Power and battery over Bluetooth LE

Use the speaker address returned by `scan`. The addresses below are examples.

```bash
python -m pyueboom state C0:28:8D:00:11:22
python -m pyueboom on C0:28:8D:00:11:22
python -m pyueboom off C0:28:8D:00:11:22
```

```python
import asyncio
from pyueboom import UEBoom


async def main():
    for speaker in await UEBoom.discover():
        print(speaker.model, speaker.is_on, speaker.battery_level, speaker.is_charging)

    speaker = UEBoom("C0:28:8D:00:11:22")
    state = await speaker.update()
    print(state.is_on, state.battery_level, state.name, state.firmware_version)


asyncio.run(main())
```

An existing scanner can call `speaker.set_ble_device_and_advertisement_data(device, advertisement)`.
A short report uses the scanner's address. A full report includes the speaker address. The
display percentage in these reports can differ from the raw GATT battery reading. A plugged-in
HYPERBOOM showed 100% in advertisements and 97% over GATT. `get_battery()` on a paired session
returns both.

The BLE power characteristic `c6d6dc0d-07f5-47ef-9b59-630622b01fd3` takes a write with
response containing the six-byte audio host address and `01` for wake or `02` for standby.
Pass `host_mac=` or `--host-mac` to request a specific paired host. All zeros leave the host
choice to the speaker. Waking does not guarantee an audio connection.
For a paired local Linux audio host, `await bluez.connect_audio(speaker.address, adapter="hci0")`
from `pyueboom.bluez` requests an audio reconnect.

Linux uses the LE ATT socket directly on a local adapter because BlueZ may otherwise choose
the Classic bearer. Proxies use Bleak. The `transport` argument accepts `auto`, `raw` and `bleak`.
A local adapter needs Bluetooth socket access. ESPHome proxies cannot carry Classic serial data.

## Settings over Bluetooth Classic

Power on the speaker and pair it with the local Linux adapter first. Close the official app if
it occupies the serial connection. The default SPP channel is 1 on the tested HYPERBOOM.
Use `channel=` or `--channel` if the device advertises a different one. The library never
initiates pairing. The first command reads settings. The second changes the active input.

```bash
python -m pyueboom controls C0:28:8D:00:11:22
python -m pyueboom controls C0:28:8D:00:11:22 --source optical
```

```python
from pyueboom import Feature, Source, UEBoom


async def select_optical(speaker: UEBoom):
    async with speaker.controls() as controls:
        if controls.supports(Feature.SOURCE) and Source.OPTICAL in await controls.get_sources():
            await controls.set_source(Source.OPTICAL)
        return await controls.get_settings()
```

A session discovers feature indices and versions before sending model-specific requests.
Setters verify the change by reading it back. Use one session for related operations and
leave its context before calling BLE methods on the same speaker. Open a new session after a
timeout, cancellation or transport error. `SpeakerControls.discover(reader, writer)` also
accepts a caller-owned, paired serial stream.

On a known legacy device, use `async with speaker.legacy_controls() as controls` or
`legacy_controls(mini=True)` for MINI BOOM. Select the protocol explicitly. Legacy EQ codes
use `LegacyPreset`. The original 16-step volume scale is selected on MINI BOOM or after an
explicit unsupported response to the 32-step query.

## Development

```bash
python -m pip install -e '.[test]' ruff
ruff check .
ruff format --check .
pytest -q
```

The tests use sanitized reports, serial replies and simulated transports. They do not require
a physical speaker. This project is independent of Logitech and Ultimate Ears.

## Credits

- [kancelott/ue-boom-2-bt-le-reverse-engineering](https://github.com/kancelott/ue-boom-2-bt-le-reverse-engineering)
- [Shingyx/BoomSwitch](https://github.com/Shingyx/BoomSwitch) (state characteristic)
- [whayn/ueboom-ctl](https://github.com/whayn/ueboom-ctl), [alessandroaime/homebridge-ueboom](https://github.com/alessandroaime/homebridge-ueboom)

## License

MIT
