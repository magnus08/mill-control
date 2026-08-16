from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

MIN_TEMP = -5.0
MAX_TEMP = 35.0
SOCKET_TYPE = "Sockets"


@dataclass
class DeviceState:
    device_id: str | None = None
    name: str | None = None
    model: str | None = None
    device_type: str | None = None
    room_id: str | None = None
    operation_mode: str | None = None
    set_temp: float | None = None
    ambient_temp: float | None = None
    humidity: float | None = None
    current_power_w: float | None = None
    is_heating: bool = False
    power_status: bool | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def is_room_controlled(self) -> bool:
        return self.operation_mode == "weekly_program"


@dataclass
class RoomState:
    room_id: str | None = None
    name: str | None = None
    mode: str | None = None
    active_mode: str | None = None
    avg_temp: float | None = None
    humidity: float | None = None
    away_temp: float | None = None
    comfort_temp: float | None = None
    sleep_temp: float | None = None
    devices: list[DeviceState] = field(default_factory=list)

    def sockets(self) -> list[DeviceState]:
        return [d for d in self.devices if d.device_type == SOCKET_TYPE]


@dataclass
class HourlyPrice:
    start: datetime
    eur_per_kwh: float


@dataclass
class PriceForecast:
    prices: list[HourlyPrice] = field(default_factory=list)

    def factor_at(self, when: datetime, lookahead_hours: int = 12) -> float | None:
        """Normalized cost factor in [0, 1] for the window starting at `when`.

        1.0 = `when` is the cheapest hour in the window, 0.0 = the most
        expensive. Returns None if the window has no price data.
        """
        end = when + timedelta(hours=lookahead_hours)
        window = [p for p in self.prices if when <= p.start < end]
        if not window:
            return None
        current = window[0].eur_per_kwh
        lo = min(p.eur_per_kwh for p in window)
        hi = max(p.eur_per_kwh for p in window)
        if hi == lo:
            return 1.0
        return (hi - current) / (hi - lo)
