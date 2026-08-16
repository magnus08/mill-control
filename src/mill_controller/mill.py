from __future__ import annotations

import logging

import httpx

from .models import DeviceState, RoomState, SOCKET_TYPE

log = logging.getLogger(__name__)

API_ENDPOINT = "https://api.millnorwaycloud.com/"
TIMEOUT = 15

MODE_INDIVIDUAL = "control_individually"


class MillError(Exception):
    pass


def _parse_device(raw: dict) -> DeviceState:
    m = raw.get("lastMetrics") or {}
    device_type = (raw.get("deviceType") or {}).get("parentType") or {}
    child_type = (raw.get("deviceType") or {}).get("childType") or {}
    reported = (raw.get("deviceSettings") or {}).get("reported") or {}
    return DeviceState(
        device_id=raw.get("deviceId"),
        name=raw.get("customName"),
        model=child_type.get("name"),
        device_type=device_type.get("name"),
        room_id=raw.get("roomId"),
        operation_mode=reported.get("operation_mode"),
        set_temp=m.get("temperature"),
        ambient_temp=m.get("temperatureAmbient"),
        humidity=m.get("humidity"),
        current_power_w=m.get("currentPower"),
        is_heating=bool((m.get("heaterFlag") or 0) > 0),
        power_status=bool((m.get("powerStatus") or 0) > 0),
    )


class MillClient:
    def __init__(self, username: str, password: str):
        self._username = username
        self._password = password
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._client = httpx.AsyncClient(base_url=API_ENDPOINT, timeout=TIMEOUT)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def connect(self) -> None:
        resp = await self._client.post(
            "customer/auth/sign-in",
            json={"login": self._username, "password": self._password},
        )
        resp.raise_for_status()
        data = resp.json()
        self._access_token = data.get("idToken")
        self._refresh_token = data.get("refreshToken")
        if not self._access_token:
            raise MillError(f"sign-in failed: {data}")

    async def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {self._access_token}"}
        resp = await self._client.request(method, path, json=body, headers=headers)
        if resp.status_code == 401:
            await self._refresh()
            resp = await self._client.request(method, path, json=body, headers=headers)
        if resp.status_code == 429:
            raise MillError("rate limited by Mill API")
        resp.raise_for_status()
        return resp.json()

    async def _refresh(self) -> None:
        resp = await self._client.post(
            "customer/auth/refresh",
            headers={"Authorization": f"Bearer {self._refresh_token}"},
        )
        if resp.status_code == 401:
            log.info("token refresh rejected, re-authenticating")
            await self.connect()
            return
        resp.raise_for_status()
        data = resp.json()
        self._access_token = data.get("idToken")
        self._refresh_token = data.get("refreshToken")

    async def get_rooms(self) -> list[RoomState]:
        rooms: dict[str, RoomState] = {}
        houses = (await self._request("GET", "houses")).get("ownHouses", [])
        for home in houses:
            home_id = home["id"]
            rooms_raw = await self._request("GET", f"houses/{home_id}/devices")
            for room in rooms_raw:
                room_id = room.get("roomId")
                if not room_id:
                    continue
                detail = await self._request("GET", f"rooms/{room_id}/devices")
                rooms[room_id] = RoomState(
                    room_id=room_id,
                    name=detail.get("name") or "",
                    mode=detail.get("mode"),
                    active_mode=detail.get("activeModeFromWeeklyProgram"),
                    avg_temp=detail.get("averageTemperature"),
                    humidity=detail.get("roomHumidity"),
                    away_temp=detail.get("roomAwayTemperature"),
                    comfort_temp=detail.get("roomComfortTemperature"),
                    sleep_temp=detail.get("roomSleepTemperature"),
                    devices=[_parse_device(d) for d in detail.get("devices", [])],
                )
        return list(rooms.values())

    async def set_device_temp(self, device_id: str, device_type: str, temp: float) -> None:
        payload = {
            "deviceType": device_type,
            "enabled": True,
            "settings": {
                "operation_mode": MODE_INDIVIDUAL,
                "temperature_normal": round(temp, 1),
            },
        }
        log.info("PATCH devices/%s settings -> %s", device_id, payload["settings"])
        await self._request("PATCH", f"devices/{device_id}/settings", payload)
