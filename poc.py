#!/usr/bin/env python3
"""PoC client for the Mill Norway cloud API.

Investigation goals:
  1. Authenticate against api.millnorwaycloud.com
  2. List houses/rooms/devices and read temp + humidity from plugs
  3. Try setting a goal temperature on an individual plug
  4. Inspect the raw device settings schema (--raw)

Usage:
  export MILL_USERNAME=you@example.com MILL_PASSWORD=...
  python3 poc.py                    # list topology + plug temp/humidity
  python3 poc.py --raw              # dump raw JSON per device
  python3 poc.py --device <id> --set-temp 18.5   # set plug goal temp
  python3 poc.py --device <id> --set-temp off    # switch plug off
"""

import argparse
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = "https://api.millnorwaycloud.com/"
TIMEOUT = 15

DEVICE_TYPE_HEATERS = "Heaters"
DEVICE_TYPE_SOCKETS = "Sockets"
DEVICE_TYPE_SENSORS = "Sensors"

MODE_INDIVIDUAL = "control_individually"
MODE_OFF = "off"


class ApiError(Exception):
    def __init__(self, status, path, body):
        self.status = status
        self.path = path
        self.body = body
        super().__init__(f"HTTP {status} on {path}: {body}")


def request(path, method="GET", body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, path, e.read().decode(errors="replace")) from None


class Mill:
    def __init__(self, username, password):
        self.username = username
        self.password = password
        self.access_token = None
        self.refresh_token = None
        self.user_id = None

    def sign_in(self):
        data = request("customer/auth/sign-in", "POST",
                       {"login": self.username, "password": self.password})
        self.access_token = data.get("idToken")
        self.refresh_token = data.get("refreshToken")
        if not self.access_token:
            raise SystemExit(f"Sign-in failed: {data}")
        details = request("customer/details", token=self.access_token)
        self.user_id = details.get("id")
        print(f"Authenticated as user {self.user_id}")

    def refresh(self):
        headers = {"Authorization": f"Bearer {self.refresh_token}"}
        req = urllib.request.Request(API + "customer/auth/refresh",
                                     method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            print(f"Token refresh failed ({e.code}); re-signing in")
            return self.sign_in()
        self.access_token = data.get("idToken")
        self.refresh_token = data.get("refreshToken")

    def call(self, path, method="GET", body=None, retries=1):
        try:
            return request(path, method, body, self.access_token)
        except ApiError as e:
            if e.status == 401 and retries > 0:
                self.refresh()
                return request(path, method, body, self.access_token)
            raise

    def get_houses(self):
        return self.call("houses").get("ownHouses", [])

    def get_devices(self):
        """Return (rooms, independent_devices, sensors) with raw dicts."""
        rooms = []
        independents = []
        sensors = []
        for home in self.get_houses():
            home_id = home["id"]
            for room in self.call(f"houses/{home_id}/devices") or []:
                devices = room.get("devices", [])
                if not devices:
                    continue
                room_id = room.get("roomId")
                room_data = self.call(f"rooms/{room_id}/devices") if room_id else {}
                for dev in devices:
                    dev["room_data"] = room_data
                    rooms.append(dev)
            indep = self.call(f"houses/{home_id}/devices/independent") or {}
            for dev in indep.get("items", []):
                independents.append(dev)
        for dev in rooms + independents:
            kind = device_type(dev)
            if kind == DEVICE_TYPE_SENSORS:
                sensors.append(dev)
        return rooms, independents, sensors

    def get_rooms(self):
        rooms_by_id = {}
        for home in self.get_houses():
            home_id = home["id"]
            for room in self.call(f"houses/{home_id}/devices") or []:
                room_id = room.get("roomId")
                if not room_id:
                    continue
                room_data = self.call(f"rooms/{room_id}/devices") or {}
                room_data["_house_id"] = home_id
                rooms_by_id[room_id] = room_data
        return list(rooms_by_id.values())


def device_type(dev):
    parent = (dev.get("deviceType") or {}).get("parentType") or {}
    return parent.get("name")


def model_of(dev):
    child = (dev.get("deviceType") or {}).get("childType")
    return (child or {}).get("name")


def metrics(dev):
    return dev.get("lastMetrics") or {}


def describe(dev):
    m = metrics(dev)
    out = {
        "id": dev.get("deviceId"),
        "name": dev.get("customName"),
        "type": device_type(dev),
        "model": model_of(dev),
        "connected": dev.get("isConnected"),
        "current_temp": m.get("temperatureAmbient"),
        "set_temp": m.get("temperature"),
        "humidity": m.get("humidity"),
        "power": m.get("powerStatus"),
        "heating": m.get("heaterFlag"),
        "current_power_w": m.get("currentPower"),
        "reported": (dev.get("deviceSettings") or {}).get("reported"),
        "desired": (dev.get("deviceSettings") or {}).get("desired"),
        "room": (dev.get("room_data") or {}).get("name"),
    }
    return out


def print_plug_table(devs):
    print(f"\n{len(devs)} device(s):")
    for d in devs:
        kind = device_type(d)
        tag = {"Heaters": "HEAT", "Sockets": "PLUG", "Sensors": "SENS"}.get(kind, "?")
        room = (d.get("room_data") or {}).get("name") or "-"
        m = metrics(d)
        print(
            f"  [{tag}] {d.get('customName')!r}  id={d.get('deviceId')}  model={model_of(d)}  "
            f"room={room}\n"
            f"        current_temp={m.get('temperatureAmbient')}  humidity={m.get('humidity')}  "
            f"set_temp={m.get('temperature')}  power={m.get('powerStatus')}  "
            f"heating={m.get('heaterFlag')}  power_w={m.get('currentPower')}\n"
            f"        reported={json.dumps((d.get('deviceSettings') or {}).get('reported'))}"
        )


def print_rooms_table(rooms):
    print(f"\n{len(rooms)} room(s):")
    for r in rooms:
        print(
            f"  room={r.get('name')!r}  id={r.get('id')}  mode={r.get('mode')}  "
            f"active={r.get('activeModeFromWeeklyProgram')}  "
            f"away={r.get('roomAwayTemperature')}  comfort={r.get('roomComfortTemperature')}  "
            f"sleep={r.get('roomSleepTemperature')}  avg_temp={r.get('averageTemperature')}  "
            f"humidity={r.get('roomHumidity')}  devices={r.get('roomTotalDevicesNumber')}  "
            f"individually_controlled={len(r.get('roomTotalIndividualControlledDeviceIds') or [])}"
        )


def find_device(devs, needle):
    for d in devs:
        if d.get("deviceId") == needle or needle.lower() in (d.get("customName") or "").lower():
            return d
    raise SystemExit(f"No device matching {needle!r}. Use --list (no --device) to see devices.")


def find_room(rooms, needle):
    for r in rooms:
        if r.get("id") == needle or needle.lower() in (r.get("name") or "").lower():
            return r
    raise SystemExit(f"No room matching {needle!r}. Use --rooms to see rooms.")


def set_plug_temp(mill, dev, temp):
    kind = device_type(dev)
    if temp == "off":
        settings = {"operation_mode": MODE_OFF}
    else:
        settings = {"operation_mode": MODE_INDIVIDUAL, "temperature_normal": float(temp)}
    payload = {"deviceType": kind, "enabled": True, "settings": settings}
    print(f"PATCH devices/{dev['deviceId']}/settings -> {json.dumps(payload)}")
    mill.call(f"devices/{dev['deviceId']}/settings", "PATCH", payload)
    time.sleep(2)
    m = metrics(dev)
    print(f"Now: set_temp={m.get('temperature')} (re-read of pre-fetch data; server may lag)")


def set_room_temp(mill, devs_in_room, temp):
    """Room goal temps are no longer writable via API (rooms/{id}/temperature is gone).

    The working write path is per-device: put every plug in the room into
    individual control at the same goal temp, which achieves room-level control
    (rooms share open-door space and converge to the same temperature).
    """
    n = 0
    for dev in devs_in_room:
        kind = device_type(dev)
        payload = {
            "deviceType": kind,
            "enabled": True,
            "settings": {
                "operation_mode": MODE_INDIVIDUAL,
                "temperature_normal": float(temp),
            },
        }
        print(f"PATCH devices/{dev['deviceId']}/settings -> {json.dumps(payload)}")
        mill.call(f"devices/{dev['deviceId']}/settings", "PATCH", payload)
        n += 1
        time.sleep(1)
    print(f"Set {n} device(s) in room to {temp} C (individual control)")


def main():
    ap = argparse.ArgumentParser(description="Mill cloud API PoC")
    ap.add_argument("--device", help="device id or name substring")
    ap.add_argument("--set-temp", help="goal temp in C, or 'off'")
    ap.add_argument("--room", help="room id or name substring")
    ap.add_argument("--set-room-temp", help="set all room schedule temps to this C value")
    ap.add_argument("--room-away", help="set room away temp (C)")
    ap.add_argument("--room-comfort", help="set room comfort temp (C)")
    ap.add_argument("--room-sleep", help="set room sleep temp (C)")
    ap.add_argument("--raw", action="store_true", help="dump full JSON per device")
    args = ap.parse_args()

    username = os.environ.get("MILL_USERNAME")
    password = os.environ.get("MILL_PASSWORD")
    if not username:
        username = input("Mill email: ")
    if not password:
        password = getpass.getpass("Mill password: ")

    mill = Mill(username, password)
    mill.sign_in()

    rooms, independents, sensors = mill.get_devices()
    all_devs = rooms + independents
    print_plug_table(all_devs)
    print_rooms_table(mill.get_rooms())

    if args.raw:
        for d in all_devs:
            print(f"\n===== {d.get('deviceId')} =====")
            print(json.dumps(d, indent=2, default=str))

    if args.set_temp:
        if not args.device:
            raise SystemExit("--set-temp requires --device")
        dev = find_device(all_devs, args.device)
        set_plug_temp(mill, dev, args.set_temp)

    room_ops = [args.set_room_temp, args.room_away, args.room_comfort, args.room_sleep]
    if any(room_ops):
        if not args.room:
            raise SystemExit("room temperature changes require --room")
        room = find_room(mill.get_rooms(), args.room)
        if args.room_away or args.room_comfort or args.room_sleep:
            print("note: rooms/{id}/temperature no longer exists on the API; per-device setting is the only write path")
        if args.set_room_temp:
            devs_in_room = [d for d in all_devs if (d.get("room_data") or {}).get("id") == room["id"]]
            set_room_temp(mill, devs_in_room, args.set_room_temp)
        if args.room_away or args.room_comfort or args.room_sleep:
            raise SystemExit("individual room schedule temps are not writable via the current API")


if __name__ == "__main__":
    sys.exit(main())
