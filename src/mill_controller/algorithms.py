from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from .models import PriceForecast, RoomState


@dataclass
class AlgorithmContext:
    room: RoomState
    outside_temp_c: float | None
    forecast: PriceForecast | None
    now: datetime
    min_temp: float
    max_temp: float
    params: dict


class Algorithm(ABC):
    name: str

    @abstractmethod
    def compute_setpoint(self, ctx: AlgorithmContext) -> float | None:
        """Goal temperature in C for the room, or None if inputs are insufficient."""


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _step_05(value: float) -> float:
    return round(value * 2) / 2


class DeltaFromOutside(Algorithm):
    """Goal = outside temperature + delta, clamped to [min, max].

    Keeping the house a few degrees above outside temperature encourages
    moisture transport out of the building instead of condensation inside.
    """

    name = "delta_from_outside"

    def compute_setpoint(self, ctx: AlgorithmContext) -> float | None:
        if ctx.outside_temp_c is None:
            return None
        delta = float(ctx.params.get("delta", 4.0))
        return _step_05(_clamp(ctx.outside_temp_c + delta, ctx.min_temp, ctx.max_temp))


class PriceAware(Algorithm):
    """Goal rises when electricity is cheap and drops toward minimum when expensive.

    Uses the hourly spot-price forecast relative to the upcoming window.
    """

    name = "price_aware"

    def compute_setpoint(self, ctx: AlgorithmContext) -> float | None:
        if not ctx.forecast:
            return None
        lookahead = int(ctx.params.get("price_lookahead_hours", 12))
        factor = ctx.forecast.factor_at(ctx.now, lookahead)
        if factor is None:
            return None
        return _step_05(_clamp(ctx.min_temp + (ctx.max_temp - ctx.min_temp) * factor, ctx.min_temp, ctx.max_temp))


_ALGORITHMS = {cls.name: cls for cls in (DeltaFromOutside, PriceAware)}


def get_algorithm(name: str) -> Algorithm:
    try:
        return _ALGORITHMS[name]()
    except KeyError:
        raise ValueError(f"unknown algorithm {name!r}; available: {sorted(_ALGORITHMS)}") from None
