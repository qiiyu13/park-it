# Busy-day soak test

Runs the real stack against simulated lane hardware and failures, then checks
that no transaction was lost or stuck and that the money totals reconcile.

```bash
.venv/bin/python -m tests.load.busy_day.run --quick   # ~200 vehicles, ~10 min
.venv/bin/python -m tests.load.busy_day.run           # 2000 vehicles, ~1.5 h
```

Run it from the repo root. Exit code 0 means every check passed, and 2 means at
least one check failed. Each run writes `report.md`, `report.json` and every
process log to `tests/load/busy_day/out/<stamp>/`, which is gitignored.

## Requirements

`initdb`, `pg_ctl`, `createdb`, `redis-server`, `redis-cli` and `pgrep` on
PATH, plus the project venv.

## What runs

**Infrastructure.** A throwaway Postgres and Redis are created in a temp dir
(ports 57432 and 57891, or any free port; never 56432). The schema comes from
`Base.metadata.create_all`, not alembic. Seeding goes through
`provision_quickstart` with:

- site "Parkir Demo Sentosa"
- N IN gates (MIXED)
- 2 OUT gates, SINGLE lane, defaults Motor and Mobil
- `grace_period_minutes=0`, so short real dwells still pay a non-zero fee
- `lane_reset_seconds=1`

Everything is stopped and removed at the end, including on Ctrl-C.

**Processes.** These are the same commands as the systemd units:

- `gunicorn -w 4 -k uvicorn.workers.UvicornWorker`
- `python -m api.app.services.event_consumer_main`
- `arq workers.settings.CriticalWorkerSettings`
- `python -m daemons.cli --gate-id GIN-0x`, one per IN gate

**Simulators.** Each gate has a Compass controller simulator. It extends
`tests/e2e/simulator/controller_sim.py`, pushes RSS edges, and answers 8-bit
STAT. Each IN gate also has a fake NETWORK ESC/POS printer, and one receipt
printer serves both OUT gates.

**Entry.** Each lane handles one car at a time: IN1, wait for the welcome
display, IN2, wait for TRIG1, IN1 off, IN3 on and off. If the gate does not
open, the driver backs up and retries.

**Exit.** Every ticket that came out of a printer is paid after a random dwell.
Two cashiers, one per OUT gate, log in and call `/api/payments/lookup` and then
`/api/payments/cash`. The cash call sends `expected_fee` and
`X-Idempotency-Key: cash:<tx id>`, exactly as `frontend/stores/gate.js` does. On
a 5xx or a network error the cashier retries with the same key.

## Failure phases

Phases are spaced at least 60 s apart and logged with timestamps:

- (a) the event consumer restarts
- (b) a gate daemon restarts
- (c) Redis stalls (`DEBUG SLEEP 5`)
- (d) Postgres restarts (`pg_ctl restart -m fast`)
- (e) the entry printers refuse connections for 30 s
- (f) one gunicorn worker is SIGKILLed

Use `--no-faults` to skip them.

## Options

| Option | Effect |
|---|---|
| `--vehicles` | Number of vehicles |
| `--in-gates` | Number of IN gates |
| `--dwell-min`, `--dwell-max` | Dwell time range |
| `--printer-outage-s` | Length of the printer outage (phase e) |
| `--respawn` | Restart crashed processes, as systemd would |
| `--keep-tmp` | Keep the temp dir |

## Not covered

- The booth bridge, including the exit relay, PASSTI e-money and Omnikey RFID
- Real controller timing and serial transports
- The nginx and browser POS
- RFID members, lost tickets and shifts
- Camera snapshots, because no cameras are configured
- Multi-hour tariff blocks, because dwell is seconds to minutes
