from datetime import datetime, timezone

from mill_controller.__main__ import format_status
from mill_controller.controller import build_status
from mill_controller.models import DeviceState, RoomState

NOW = datetime(2026, 8, 15, 12, 0, 0, tzinfo=timezone.utc)


def _device(**kw):
    defaults = dict(
        device_id="d1",
        name="plug",
        set_temp=18.0,
        ambient_temp=17.5,
        humidity=55.0,
    )
    defaults.update(kw)
    return DeviceState(**defaults)


def test_build_status_shape():
    room = RoomState(room_id="r1", name="Living room", devices=[_device()])
    data = build_status([room], outside_temp_c=10.0, latitude=60.45, longitude=22.27, when=NOW)
    assert data == {
        "timestamp": "2026-08-15T12:00:00+00:00",
        "position": {"latitude": 60.45, "longitude": 22.27},
        "outside_temp_c": 10.0,
        "rooms": [
            {
                "room_id": "r1",
                "name": "Living room",
                "sensors": [
                    {
                        "device_id": "d1",
                        "name": "plug",
                        "goal_temp_c": 18.0,
                        "temp_c": 17.5,
                        "humidity": 55.0,
                    }
                ],
            }
        ],
    }


def test_build_status_missing_values_stay_null():
    room = RoomState(
        room_id="r1",
        name="Empty",
        devices=[_device(set_temp=None, ambient_temp=None, humidity=None)],
    )
    data = build_status([room], outside_temp_c=None, latitude=60.0, longitude=22.0, when=NOW)
    assert data["outside_temp_c"] is None
    sensor = data["rooms"][0]["sensors"][0]
    assert sensor["goal_temp_c"] is None
    assert sensor["temp_c"] is None
    assert sensor["humidity"] is None


def test_build_status_no_rooms():
    data = build_status([], outside_temp_c=None, latitude=60.0, longitude=22.0, when=NOW)
    assert data["rooms"] == []


def test_build_status_json_serializable():
    import json

    room = RoomState(room_id="r1", name="Living room", devices=[_device()])
    data = build_status([room], outside_temp_c=10.0, latitude=60.45, longitude=22.27, when=NOW)
    # must not raise
    json.dumps(data)


def test_format_status_human():
    room = RoomState(room_id="r1", name="Living room", devices=[_device()])
    data = build_status([room], outside_temp_c=10.0, latitude=60.45, longitude=22.27, when=NOW)
    text = format_status(data)
    assert "Mill status (2026-08-15T12:00:00+00:00)" in text
    assert "60.45 N, 22.27 E" in text
    assert "Outside temperature: 10.0 C" in text
    assert "Living room" in text
    assert "plug" in text
    assert "goal temp: 18.0 C" in text
    assert "temp:      17.5 C" in text
    assert "humidity:  55%" in text


def test_format_status_missing_values():
    data = build_status([], outside_temp_c=None, latitude=60.0, longitude=22.0, when=NOW)
    text = format_status(data)
    assert "Outside temperature: n/a" in text
    assert "No rooms found." in text
