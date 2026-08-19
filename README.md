# mill-controller

Controller for **Mill Norway smart plugs** (GL-WIFI Socket G3/G4) that switch
electric radiators on and off. The setup targets a remote house in the Turku
archipelago that is cold and humid in winter; the goal is to keep the house at
a goal temperature chosen by a pluggable algorithm so that moisture does not
accumulate and cause odours.

The primary algorithm to test keeps the house ~3 degrees above outside temperature,
which should prevent moisture buildup.

## Disclaimer

This is a hobby project that controls electrical heating equipment. **There are
absolutely no guarantees that this will work, and it may even cause harm** (e.g.
freezing pipes, fire risk, unexpectedly high or low room temperatures). Anyone
using this code is expected to review it themselves, adapt it to their own
needs, and test it thoroughly before relying on it. You use it entirely at your
own risk.

This code is mostly generated with AI and is only parlly revewed by a human.

## How it currently works

1. A controller reads plug sensor data (temperature + humidity) and room state
   from the Mill cloud API, plus outside temperature (Open-Meteo) and Finnish
   hourly electricity prices (porssisahko.net).
2. A pluggable algorithm computes a goal temperature per room.
3. The controller pushes that goal to every smart plug in the room using
   **individual control** (`control_individually` + `temperature_normal`),
   which makes the plug switch the radiator on/off to hold the temperature.

### Why per-plug and not per-room

The Mill app and cloud API historically exposed a room-temperature write
endpoint (`rooms/{id}/temperature`). On the current API that endpoint no longer
exists (404), and the room's schedule temperatures live in a server-side "room
program" with no public write endpoint. The verified working write path is
per-device. Because rooms have open doors (and one larger shared space), setting
every plug in a room to the same goal achieves effectively room-level control.

## Physical safety setup

- My Radiators have a **manual max temperature dial**; the radiator cuts off above
  it. This acts as a failsafe if the controller or Wi-Fi fails and the power is still on.

- The Mill cloud API accepts goal temperatures from **-5 to 35 °C**; the actual
  minimum will be decided later.

- Note that my setup will NOT prevent the temperature to go below zero, so take care if
  you have water pipes that have not been emptied.

## Mill cloud API notes

- Base URL: `https://api.millnorwaycloud.com/`
- Auth is **email + password** (`POST customer/auth/sign-in` → JWT with refresh).
  Google sign-in is not supported by the API; the account needs an email/password
  credential.
- Read: rooms via `houses/{id}/devices` and `rooms/{id}/devices`; plugs report
  `temperatureAmbient`, `humidity`, setpoint, power and heating state.
- Write: `PATCH devices/{id}/settings` with `operation_mode` +
  `temperature_normal`.
- The API rate-limits (HTTP 429); the client caches outside temp (15 min) and
  price forecast (30 min) and only pushes a plug when its setpoint actually
  needs to change.

## Project layout

```
poc.py                          # throwaway CLI used to explore the Mill API
config.toml                     # runtime configuration
pyproject.toml                  # uv project + supply-chain settings
src/mill_controller/
  __main__.py                   # CLI entry point (status dump + control loop)
  mill.py                       # async Mill cloud client (auth, rooms, set temp)
  models.py                     # DeviceState / RoomState / PriceForecast
  providers.py                  # outside temp + price forecast providers
  algorithms.py                 # pluggable Algorithm interface + implementations
  controller.py                 # loop: read state -> algorithm -> apply setpoints
  config.py                     # .env loader + TOML config
tests/
  test_algorithms.py            # unit tests for algorithms and setpoint planning
```

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync --all-groups          # create venv, resolve + install locked deps
cp .env.example .env 2>/dev/null || true   # then fill in:
#   MILL_USERNAME=you@example.com
#   MILL_PASSWORD=...
#   MILL_LATITUDE=60.45      # house location; used for outside temperature
#   MILL_LONGITUDE=22.27
```

Credentials and the house location are read from the environment (a `.env`
file is loaded if present; `.env` is gitignored).

## Usage

```sh
# Print the current status (goal temps, sensor temp/humidity, outside
# temperature, timestamp, position) in human-readable form and exit
uv run python -m mill_controller

# Same status as a single-line JSON document, for parsing by other programs
uv run python -m mill_controller --json

# Preview one control cycle without touching the plugs
uv run python -m mill_controller --once --dry-run

# Apply one cycle now
uv run python -m mill_controller --once

# Run the control loop continuously (default interval: 60 minutes)
uv run python -m mill_controller --loop

# Debug logging, custom config, custom interval
uv run python -m mill_controller --loop -v --config config.toml --interval-minutes 30
```

`--json` (and the default status print) is read-only: it fetches state and
never pushes setpoints. The status snapshot has this shape:

```json
{
  "timestamp": "2026-08-15T12:00:00+00:00",
  "position": {"latitude": 60.45, "longitude": 22.27},
  "outside_temp_c": 12.3,
  "rooms": [
    {
      "room_id": "…",
      "name": "Living room",
      "sensors": [
        {"device_id": "…", "name": "plug1", "goal_temp_c": 18.0,
         "temp_c": 17.8, "humidity": 55.0}
      ]
    }
  ]
}
```

`timestamp` is UTC (ISO 8601 with explicit offset); `goal_temp_c` is the
setpoint currently pushed to the plug; missing values are `null`.

The controller only pushes a new setpoint to a plug when the algorithm's target
moves by at least `change_threshold_c` (default 0.5 °C) from what the plug is
currently set to.

## Configuration (`config.toml`)

```toml
[controller]
algorithm = "delta_from_outside"   # see algorithms below
interval_minutes = 60              # how often the loop runs
change_threshold_c = 0.5           # min setpoint delta before pushing
rooms = []                         # restrict to named rooms; empty = all
exclude_devices = []               # plug name substrings to never touch
min_temp = 12.0                    # floor the algorithm may go down to (-5..35)
max_temp = 21.0                    # ceiling; should match the radiator dial max

[algorithm.delta_from_outside]
delta = 4.0

[algorithm.price_aware]
price_lookahead_hours = 12
```

## Algorithms

`Algorithm` is an abstract class in `algorithms.py`; implement
`compute_setpoint(ctx)` and register it in the `_ALGORITHMS` dict, then select
it via `controller.algorithm` in `config.toml`.

Each `AlgorithmContext` provides the room state (incl. plug sensors), outside
temperature, price forecast, current time, the configured `min_temp`/`max_temp`
band, and the algorithm's own parameters. Returning `None` means "insufficient
data" and the controller keeps the current setpoints.

- **`delta_from_outside`** — goal = outside temperature + `delta`, clamped to the
  `[min_temp, max_temp]` band. Keeping the house a few degrees above the outside
  temperature promotes moisture transport out of the building instead of
  condensation inside.
- **`price_aware`** — goal interpolates linearly between `min_temp` (most
  expensive hour) and `max_temp` (cheapest hour) over the next
  `price_lookahead_hours`, warming the house when electricity is cheap.

## Supply-chain hardening

`pyproject.toml` sets:

```toml
[tool.uv]
exclude-newer = "2026-08-08T00:00:00Z"   # deps must have been uploaded before this date
```

At lock time this restricts resolution to packages at least 7 days old, reducing
exposure to brand-new (possibly malicious) releases. `uv.lock` pins exact
versions with hashes, which uv verifies on sync. To refresh dependencies, bump
`exclude-newer` forward to `now - 7 days` and run `uv lock --refresh`.

## Tests

```sh
uv run --all-groups pytest
```

Unit tests cover the algorithms (delta clamping, price interpolation, missing
data) and the setpoint planning logic (thresholds, room-controlled plugs,
exclusions).
