from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field

DEFAULT_CONFIG = """
[controller]
algorithm = "delta_from_outside"
interval_minutes = 60
change_threshold_c = 0.5
rooms = []
exclude_devices = []
min_temp = 12.0
max_temp = 21.0

[algorithm.delta_from_outside]
delta = 4.0

[algorithm.price_aware]
price_lookahead_hours = 12
"""


def load_env(path: str = ".env") -> None:
    """Minimal .env loader; existing environment variables win."""
    if not os.path.exists(path):
        return
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Config:
    mill_username: str
    mill_password: str
    latitude: float
    longitude: float
    algorithm: str
    interval_minutes: int
    change_threshold_c: float
    min_temp: float
    max_temp: float
    rooms: list[str] = field(default_factory=list)
    exclude_devices: list[str] = field(default_factory=list)
    algorithm_params: dict = field(default_factory=dict)


def load_config(path: str = "config.toml") -> Config:
    load_env()
    username = os.environ.get("MILL_USERNAME", "")
    password = os.environ.get("MILL_PASSWORD", "")
    if not username or not password:
        raise SystemExit("MILL_USERNAME and MILL_PASSWORD must be set (see .env)")

    if os.path.exists(path):
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    else:
        data = tomllib.loads(DEFAULT_CONFIG)

    controller = data.get("controller", {})
    algorithm = controller.get("algorithm", "delta_from_outside")
    params = dict(data.get("algorithm", {}).get(algorithm, {}))

    min_temp = float(controller.get("min_temp", 12.0))
    max_temp = float(controller.get("max_temp", 21.0))
    if min_temp > max_temp:
        raise SystemExit(f"config error: min_temp ({min_temp}) > max_temp ({max_temp})")

    return Config(
        mill_username=username,
        mill_password=password,
        latitude=float(os.environ.get("MILL_LATITUDE", 60.45)),
        longitude=float(os.environ.get("MILL_LONGITUDE", 22.27)),
        algorithm=algorithm,
        interval_minutes=int(controller.get("interval_minutes", 60)),
        change_threshold_c=float(controller.get("change_threshold_c", 0.5)),
        min_temp=min_temp,
        max_temp=max_temp,
        rooms=[str(r) for r in controller.get("rooms", [])],
        exclude_devices=[str(d) for d in controller.get("exclude_devices", [])],
        algorithm_params=params,
    )
