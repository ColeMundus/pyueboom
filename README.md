# pyueboom

Control Ultimate Ears BOOM, MEGABOOM and HYPERBOOM speakers from Python or the command line.
Bluetooth LE lets you wake a speaker, put it in standby and check its battery without pairing.

For Home Assistant, install the [UE BOOM integration](https://github.com/ColeMundus/ha-ueboom/tree/feature/hyperboom).

## Install and find your speaker

With Python 3.12 or newer, run these commands in a virtual environment.

```bash
python -m pip install https://github.com/ColeMundus/pyueboom/archive/refs/heads/feature/hyperboom.zip
python -m pyueboom scan
```

The scan shows nearby speakers and their battery levels without connecting.
Replace the example address below with the Bluetooth address from the scan.

```bash
python -m pyueboom state C0:28:8D:00:11:22
```

Replace `state` with `on` to wake the speaker or `off` for standby.
Use `on` with `--host-mac` and a paired host's Bluetooth address to request an audio connection.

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

Use `await speaker.power_on()` to wake the speaker and `await speaker.power_off()` for standby.
For passive updates, `await UEBoom.discover()` returns nearby speakers and their advertised state.

## HYPERBOOM settings

Turn on the speaker and pair it with a local Linux Bluetooth adapter.
These controls use Bluetooth Classic, which BLE proxies cannot carry.

```bash
python -m pyueboom controls C0:28:8D:00:11:22
python -m pyueboom controls C0:28:8D:00:11:22 --source optical
```

The first command reads the settings. The second switches to the optical input.
Run `python -m pyueboom controls --help` for volume, EQ and other options.

To list the available inputs in Python, use `speaker.controls()`.

```python
from pyueboom import UEBoom


async def get_inputs(speaker: UEBoom):
    async with speaker.controls() as controls:
        return await controls.get_sources()
```

## Compatibility

Power and battery have been tested on BOOM 3 and HYPERBOOM. On Linux the local
adapter needs Bluetooth socket access. Older speakers have experimental support
through `speaker.legacy_controls()` (use `mini=True` for MINI BOOM).
BLAST and MEGABLAST support passive readings only.

## Credits

This MIT-licensed fork of [milliamp/pyueboom](https://github.com/milliamp/pyueboom)
is independent of Logitech and Ultimate Ears.

- [kancelott/ue-boom-2-bt-le-reverse-engineering](https://github.com/kancelott/ue-boom-2-bt-le-reverse-engineering)
- [Shingyx/BoomSwitch](https://github.com/Shingyx/BoomSwitch) (state characteristic)
- [whayn/ueboom-ctl](https://github.com/whayn/ueboom-ctl), [alessandroaime/homebridge-ueboom](https://github.com/alessandroaime/homebridge-ueboom)
