from __future__ import annotations

import argparse
import asyncio
import json
import logging

from .config import load_config
from .controller import Controller


def _fmt_temp(value: float | None) -> str:
    return f"{value:.1f} C" if value is not None else "n/a"


def _fmt_humidity(value: float | None) -> str:
    return f"{value:.0f}%" if value is not None else "n/a"


def format_status(data: dict) -> str:
    """Render a status snapshot (see controller.build_status) as text."""
    pos = data["position"]
    lines = [
        f"Mill status ({data['timestamp']})",
        f"Position: {pos['latitude']} N, {pos['longitude']} E",
        f"Outside temperature: {_fmt_temp(data['outside_temp_c'])}",
        "",
    ]
    rooms = data["rooms"]
    if not rooms:
        lines.append("No rooms found.")
    for room in rooms:
        lines.append(f"Room: {room['name']}")
        for sensor in room["sensors"]:
            label = sensor["name"] or sensor["device_id"] or "unknown device"
            lines.append(f"  {label}")
            lines.append(f"    goal temp: {_fmt_temp(sensor['goal_temp_c'])}")
            lines.append(f"    temp:      {_fmt_temp(sensor['temp_c'])}")
            lines.append(f"    humidity:  {_fmt_humidity(sensor['humidity'])}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="Mill radiator controller")
    ap.add_argument("--config", default="config.toml", help="TOML config file")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument(
        "--json",
        action="store_true",
        help="print a one-shot JSON status snapshot and exit",
    )
    mode.add_argument(
        "--once",
        action="store_true",
        help="run a single control cycle and exit",
    )
    mode.add_argument(
        "--loop",
        action="store_true",
        help="run the control loop continuously instead of printing status",
    )
    ap.add_argument("--dry-run", action="store_true", help="compute setpoints but do not push to plugs")
    ap.add_argument("--interval-minutes", type=int, help="override update interval")
    ap.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if not args.verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)

    config = load_config(args.config)
    if args.interval_minutes:
        config.interval_minutes = args.interval_minutes

    controller = Controller(config, dry_run=args.dry_run)

    async def run() -> None:
        await controller.start()
        try:
            if not (args.once or args.loop):
                data = await controller.status()
                if args.json:
                    print(json.dumps(data, ensure_ascii=False))
                else:
                    print(format_status(data), end="")
                return
            await controller.tick()
            if args.once:
                return
            while True:
                await asyncio.sleep(config.interval_minutes * 60)
                await controller.tick()
        finally:
            await controller.stop()

    asyncio.run(run())


if __name__ == "__main__":
    main()
