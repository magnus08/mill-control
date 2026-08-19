from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from .algorithms import AlgorithmContext, get_algorithm
from .config import Config
from .mill import MillClient
from .models import MAX_TEMP, MIN_TEMP, DeviceState, PriceForecast, RoomState
from .providers import OutsideTempProvider, PriceProvider

log = logging.getLogger(__name__)

OUTSIDE_TTL = 15 * 60
PRICE_TTL = 30 * 60


def plan_room(room: RoomState, target: float, threshold: float, exclude: list[str]) -> list[tuple[str, float]]:
    """Select plugs that need their setpoint updated to `target`.

    A plug is included when it is a socket, is not excluded by name, and either
    is not currently in individual control or differs from the target by at
    least `threshold` degrees.
    """
    out = []
    for dev in room.sockets():
        if any(sub in (dev.name or "").lower() for sub in exclude):
            continue
        current = dev.set_temp if dev.operation_mode == "control_individually" else None
        if current is None or abs(target - current) >= threshold:
            out.append((dev.device_id, target))
    return out


def build_status(
    rooms: list[RoomState],
    outside_temp_c: float | None,
    latitude: float,
    longitude: float,
    when: datetime,
) -> dict:
    """Assemble a JSON-serializable status snapshot of the house.

    `when` should be a timezone-aware UTC timestamp; it is emitted as ISO 8601
    with an explicit UTC offset. Every value in the result is JSON-native
    (None, float, str, dict, list) so it can be dumped as-is.
    """
    return {
        "timestamp": when.isoformat(),
        "position": {"latitude": latitude, "longitude": longitude},
        "outside_temp_c": outside_temp_c,
        "rooms": [
            {
                "room_id": room.room_id,
                "name": room.name,
                "sensors": [
                    {
                        "device_id": device.device_id,
                        "name": device.name,
                        "goal_temp_c": device.set_temp,
                        "temp_c": device.ambient_temp,
                        "humidity": device.humidity,
                    }
                    for device in room.devices
                ],
            }
            for room in rooms
        ],
    }


class Controller:
    def __init__(self, config: Config, dry_run: bool = False):
        self.config = config
        self.dry_run = dry_run
        self.mill = MillClient(config.mill_username, config.mill_password)
        self.weather = OutsideTempProvider(config.latitude, config.longitude)
        self.prices = PriceProvider()
        self.algorithm = get_algorithm(config.algorithm)
        self._exclude = [d.lower() for d in config.exclude_devices]
        self._outside_cache: tuple[float, float] | None = None
        self._forecast_cache: tuple[PriceForecast, float] | None = None

    async def start(self) -> None:
        await self.mill.connect()

    async def status(self) -> dict:
        """One-shot read-only snapshot: room/device state + outside temperature.

        Never pushes setpoints; suitable for `--json` output.
        """
        rooms = await self.mill.get_rooms()
        outside = await self._outside_temp()
        return build_status(
            rooms,
            outside,
            self.config.latitude,
            self.config.longitude,
            datetime.now(timezone.utc),
        )

    async def stop(self) -> None:
        await self.mill.aclose()
        await self.weather.aclose()
        await self.prices.aclose()

    async def _outside_temp(self) -> float | None:
        now = time.monotonic()
        if self._outside_cache and now - self._outside_cache[1] < OUTSIDE_TTL:
            return self._outside_cache[0]
        try:
            temp = await self.weather.current_temp_c()
        except Exception:
            log.exception("failed to fetch outside temperature")
            return self._outside_cache[0] if self._outside_cache else None
        self._outside_cache = (temp, now)
        return temp

    async def _forecast(self) -> PriceForecast | None:
        now = time.monotonic()
        if self._forecast_cache and now - self._forecast_cache[1] < PRICE_TTL:
            return self._forecast_cache[0]
        try:
            forecast = await self.prices.forecast()
        except Exception:
            log.exception("failed to fetch price forecast")
            return self._forecast_cache[0] if self._forecast_cache else None
        self._forecast_cache = (forecast, now)
        return forecast

    def _wants(self, room: RoomState) -> bool:
        if self.config.rooms and room.name not in self.config.rooms:
            return False
        return bool(room.sockets())

    async def tick(self) -> None:
        rooms = await self.mill.get_rooms()
        if not rooms:
            log.warning("no rooms found on account")
            return
        outside = await self._outside_temp()
        forecast = await self._forecast()

        for room in rooms:
            if not self._wants(room):
                continue
            ctx = AlgorithmContext(
                room=room,
                outside_temp_c=outside,
                forecast=forecast,
                now=datetime.now(timezone.utc),
                min_temp=self.config.min_temp,
                max_temp=self.config.max_temp,
                params=self.config.algorithm_params,
            )
            target = self.algorithm.compute_setpoint(ctx)
            if target is None:
                log.info("%s: no setpoint (insufficient data)", room.name)
                continue
            target = round(max(MIN_TEMP, min(MAX_TEMP, target)), 1)

            planned = plan_room(room, target, self.config.change_threshold_c, self._exclude)
            if not planned:
                log.info("%s: setpoint %s C, no plug changes needed", room.name, target)
                continue

            for device_id, temp in planned:
                if self.dry_run:
                    log.info("[dry-run] %s: would set plug %s to %s C", room.name, device_id, temp)
                else:
                    await self.mill.set_device_temp(device_id, "Sockets", temp)
            log.info("%s: setpoint %s C applied to %d plug(s)", room.name, target, len(planned))
