from __future__ import annotations

import argparse
import asyncio
import logging

from .config import load_config
from .controller import Controller


def main() -> None:
    ap = argparse.ArgumentParser(description="Mill radiator controller")
    ap.add_argument("--config", default="config.toml", help="TOML config file")
    ap.add_argument("--once", action="store_true", help="run a single cycle and exit")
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
            await controller.tick()
            if not args.once:
                while True:
                    await asyncio.sleep(config.interval_minutes * 60)
                    await controller.tick()
        finally:
            await controller.stop()

    asyncio.run(run())


if __name__ == "__main__":
    main()
