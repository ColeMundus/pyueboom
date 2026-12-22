"""Find and control Ultimate Ears speakers over Bluetooth."""

from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import asdict
from enum import IntEnum

from .controls import Preset, Source
from .device import UEBoom
from .exceptions import UEBoomError


def _option(item: IntEnum) -> str:
    return item.name.lower().replace("_", "-")


SOURCES = {_option(item): item for item in Source}
PRESETS = {_option(item): item for item in Preset}


def _percent(value: int | None) -> str:
    return f"{value}%" if value is not None else "unknown"


async def _controls(speaker: UEBoom, args: argparse.Namespace) -> None:
    async with speaker.controls(channel=args.channel) as controls:
        if args.source is not None:
            await controls.set_source(SOURCES[args.source])
        if args.preset is not None:
            await controls.set_eq(PRESETS[args.preset])
        if args.adaptive_eq is not None:
            await controls.set_adaptive_eq(args.adaptive_eq == "on")
        if args.sounds is not None:
            await controls.set_sounds(args.sounds == "on")
        if args.auto_sleep is not None:
            await controls.set_auto_sleep(args.auto_sleep)
        if args.volume is not None:
            await controls.set_volume(args.volume)
        settings = await controls.get_settings()

    for key, value in asdict(settings).items():
        if value is None or value == () or (key == "volume_max" and settings.volume is None):
            continue
        if isinstance(value, tuple):
            value = ", ".join(_option(item) for item in value)
        elif isinstance(value, IntEnum):
            value = _option(value)
        print(f"{key}: {value}")


async def _main(args: argparse.Namespace) -> None:
    if args.command == "scan":
        for speaker in await UEBoom.discover():
            power = "on" if speaker.is_on else "standby"
            print(
                f"{speaker.address}  {speaker.model or 'UE'}  {power}  "
                f"display {_percent(speaker.battery_level)}"
            )
        return
    boom = UEBoom(
        args.address,
        host_mac=args.host_mac,
        adapter_address=args.adapter,
        transport=args.transport,
    )
    if args.command == "controls":
        await _controls(boom, args)
        return
    if args.command == "on":
        await boom.power_on()
    elif args.command == "off":
        await boom.power_off()
    state = await boom.update()
    print(
        f"{state.name or boom.address}: {'on' if state.is_on else 'standby'} "
        f"(0x{state.power_state:02x}), raw battery {_percent(state.battery_level)}, "
        f"firmware {state.firmware_version or 'unknown'}"
    )


def main() -> None:
    """Run a scan, BLE operation or paired settings session."""
    parser = argparse.ArgumentParser(prog="pyueboom", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scan", help="list nearby speakers without connecting")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("address", help="speaker Bluetooth address")
    common.add_argument("--adapter", help="local adapter address to connect from")
    common.add_argument("-v", "--verbose", action="store_true")
    common.set_defaults(host_mac=None, transport="auto")
    for command in ("on", "off", "state"):
        ble = commands.add_parser(command, parents=[common])
        ble.add_argument("--host-mac", help="audio host (default: last host)")
        ble.add_argument("--transport", choices=["auto", "raw", "bleak"], default="auto")

    controls = commands.add_parser("controls", parents=[common], help="paired Classic settings")
    controls.add_argument("--channel", type=int, default=1)
    controls.add_argument("--source", choices=SOURCES)
    controls.add_argument("--preset", choices=PRESETS)
    controls.add_argument("--adaptive-eq", choices=["on", "off"])
    controls.add_argument("--sounds", choices=["on", "off"])
    controls.add_argument("--volume", type=int, choices=range(32), metavar="0..31")
    controls.add_argument("--auto-sleep", type=int, choices=range(256), metavar="MINUTES")

    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if getattr(args, "verbose", False) else logging.WARNING)
    try:
        asyncio.run(_main(args))
    except (UEBoomError, ValueError) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
