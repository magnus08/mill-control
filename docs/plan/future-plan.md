# Future plan

Rough outline for the next steps. Not detailed - we'll flesh these out later.

## 1. Scheduled runs from the home server

Run the controller on a schedule instead of a foreground loop.

- Options: cron, or a systemd service/timer (preferred for logging, restart on
  failure, startup ordering).
- Likely: keep the current `interval_minutes` loop, or switch to
  `systemd.timer` + `--once`.

## 2. Persist per-plug readings

Save periodic samples per plug: current temp, set temp, humidity (and likely
power/heating state).

- Open question: **PostgreSQL vs SQLite**.
  - SQLite: zero-admin, single file, fine for one house and a handful of plugs.
  - Postgres: better if we later run it in Docker with other services, or want
    to query history from multiple clients / dashboards.

## 3. Dashboard web page

- Poll current values (no more often than every 5 minutes).
- Show current values per plug plus a calculated average across plugs.
- Graphs of historical values (temp / set temp / humidity).
- Likely a small app (e.g. FastAPI/Flask + a charting lib) reading from the DB.

## 4. Containerise

- Wrap controller (+ dashboard, + db if postgres) in Docker / docker compose
  for easy deploy to the home server.
