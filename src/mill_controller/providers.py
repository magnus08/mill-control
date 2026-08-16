from __future__ import annotations

import logging
from datetime import datetime

import httpx

from .models import HourlyPrice, PriceForecast

log = logging.getLogger(__name__)

TIMEOUT = 15


class OutsideTempProvider:
    """Current outside temperature via Open-Meteo (free, no API key)."""

    def __init__(self, latitude: float, longitude: float):
        self._lat = latitude
        self._lon = longitude
        self._client = httpx.AsyncClient(timeout=TIMEOUT)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def current_temp_c(self) -> float | None:
        resp = await self._client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": self._lat, "longitude": self._lon, "current": "temperature_2m"},
        )
        resp.raise_for_status()
        current = resp.json().get("current") or {}
        return current.get("temperature_2m")


class PriceProvider:
    """Finnish hourly spot prices from porssisahko.net.

    The API reports prices in cents/kWh; they are converted to EUR/kWh.
    """

    def __init__(self):
        self._client = httpx.AsyncClient(timeout=TIMEOUT)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def forecast(self) -> PriceForecast:
        resp = await self._client.get("https://api.porssisahko.net/v1/latest-prices.json")
        resp.raise_for_status()
        prices = [
            HourlyPrice(
                start=datetime.fromisoformat(item["startDate"].replace("Z", "+00:00")),
                eur_per_kwh=item["price"] / 100.0,
            )
            for item in resp.json().get("prices", [])
        ]
        prices.sort(key=lambda p: p.start)
        return PriceForecast(prices)
