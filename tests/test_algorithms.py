from datetime import datetime, timedelta, timezone

from mill_controller.algorithms import DeltaFromOutside, PriceAware, AlgorithmContext
from mill_controller.controller import plan_room
from mill_controller.models import DeviceState, HourlyPrice, PriceForecast, RoomState

NOW = datetime(2026, 8, 15, 12, 0, tzinfo=timezone.utc)


def _room(devices=None):
    return RoomState(room_id="r1", name="Room", avg_temp=20.0, devices=devices or [])


def _ctx(**kw):
    defaults = dict(room=_room(), outside_temp_c=None, forecast=None, now=NOW,
                    min_temp=-5.0, max_temp=35.0, params={})
    defaults.update(kw)
    return AlgorithmContext(**defaults)


def _device(device_id="d1", op_mode="control_individually", set_temp=20.0):
    return DeviceState(
        device_id=device_id,
        name="plug",
        device_type="Sockets",
        operation_mode=op_mode,
        set_temp=set_temp,
        ambient_temp=21.0,
    )


def test_delta_from_outside_basic():
    alg = DeltaFromOutside()
    ctx = _ctx(outside_temp_c=10.0, min_temp=12.0, max_temp=21.0, params={"delta": 4.0})
    assert alg.compute_setpoint(ctx) == 14.0


def test_delta_from_outside_clamped_to_min():
    alg = DeltaFromOutside()
    ctx = _ctx(outside_temp_c=-10.0, min_temp=12.0, max_temp=21.0, params={"delta": 4.0})
    assert alg.compute_setpoint(ctx) == 12.0


def test_delta_from_outside_clamped_to_max():
    alg = DeltaFromOutside()
    ctx = _ctx(outside_temp_c=30.0, min_temp=12.0, max_temp=21.0, params={"delta": 4.0})
    assert alg.compute_setpoint(ctx) == 21.0


def test_delta_from_outside_no_outside_temp():
    alg = DeltaFromOutside()
    assert alg.compute_setpoint(_ctx(outside_temp_c=None)) is None


def test_price_aware_cheap_now():
    forecast = PriceForecast([
        HourlyPrice(start=NOW, eur_per_kwh=0.02),
        HourlyPrice(start=NOW + timedelta(hours=1), eur_per_kwh=0.50),
    ])
    alg = PriceAware()
    ctx = _ctx(forecast=forecast, min_temp=12.0, max_temp=21.0, params={"price_lookahead_hours": 2})
    assert alg.compute_setpoint(ctx) == 21.0


def test_price_aware_expensive_now():
    forecast = PriceForecast([
        HourlyPrice(start=NOW, eur_per_kwh=0.50),
        HourlyPrice(start=NOW + timedelta(hours=1), eur_per_kwh=0.02),
    ])
    alg = PriceAware()
    ctx = _ctx(forecast=forecast, min_temp=12.0, max_temp=21.0, params={"price_lookahead_hours": 2})
    assert alg.compute_setpoint(ctx) == 12.0


def test_price_aware_no_forecast():
    alg = PriceAware()
    assert alg.compute_setpoint(_ctx(forecast=None)) is None


def test_plan_room_updates_when_outside_threshold():
    room = _room([_device(set_temp=20.0)])
    assert plan_room(room, 14.0, 0.5, []) == [("d1", 14.0)]


def test_plan_room_skips_small_change():
    room = _room([_device(set_temp=20.0)])
    assert plan_room(room, 20.3, 0.5, []) == []


def test_plan_room_includes_room_controlled_plug():
    room = _room([_device(op_mode="weekly_program", set_temp=None)])
    assert plan_room(room, 16.0, 0.5, []) == [("d1", 16.0)]


def test_plan_room_respects_exclusions():
    room = _room([_device(set_temp=20.0)])
    assert plan_room(room, 14.0, 0.5, ["plug"]) == []
