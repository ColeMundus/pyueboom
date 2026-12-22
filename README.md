# pyueboom

An async Python library and command-line tool for Ultimate Ears Bluetooth speakers.
Check battery and power over Bluetooth LE, or pair locally for additional controls.
Available features depend on the speaker and firmware.

For Home Assistant, use the [UE BOOM integration](https://github.com/ColeMundus/ha-ueboom/tree/feature/hyperboom).

## Getting started

[Download the source](https://github.com/ColeMundus/pyueboom/archive/refs/heads/feature/hyperboom.zip)
and extract it. In the project directory, use a Python 3.12+ virtual environment.

```bash
python -m pip install .
python -m pyueboom scan
```

Scanning reads nearby advertisements without connecting. Use an address from the scan.

```bash
python -m pyueboom state C0:28:8D:00:11:22
```

On speakers with remote power, replace `state` with `on` or `off` for wake or standby.
To request audio from a paired host, add `--host-mac HOST_ADDRESS` to `on`.

## Python example

```python
import asyncio
from pyueboom import UEBoom


async def main():
    speaker = UEBoom("C0:28:8D:00:11:22")
    state = await speaker.update()
    print(state.name, state.is_on, state.battery_level)


asyncio.run(main())
```

Use `await speaker.power_on()` or `await speaker.power_off()` for power control.
For passive readings, use `await UEBoom.discover()`.

## Paired controls

Turn the speaker on and pair it with a local Linux Bluetooth Classic adapter.
The process needs Bluetooth socket access. BLE proxies cannot carry these commands.

```bash
python -m pyueboom controls C0:28:8D:00:11:22
python -m pyueboom controls --help
```

Run `controls` without options to see the speaker's settings. In Python, use `get_settings()`.

```python
from pyueboom import UEBoom


async def read_settings(speaker: UEBoom):
    async with speaker.controls() as controls:
        return await controls.get_settings()
```

## Credits

This MIT-licensed fork of [milliamp/pyueboom](https://github.com/milliamp/pyueboom)
is independent of Logitech and Ultimate Ears.

- [kancelott/ue-boom-2-bt-le-reverse-engineering](https://github.com/kancelott/ue-boom-2-bt-le-reverse-engineering)
- [Shingyx/BoomSwitch](https://github.com/Shingyx/BoomSwitch) (state characteristic)
- [whayn/ueboom-ctl](https://github.com/whayn/ueboom-ctl), [alessandroaime/homebridge-ueboom](https://github.com/alessandroaime/homebridge-ueboom)
