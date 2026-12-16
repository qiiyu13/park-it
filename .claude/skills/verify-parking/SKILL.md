---
name: verify-parking
description: Launch an isolated E-Parking v2 instance (FastAPI + Nuxt web UI on fresh Postgres/Redis) and drive the admin dashboard and POS kiosk in a real browser with Playwright to prove a feature works, capturing screenshots plus DB side effects. Use after changing anything user-facing in frontend/ or api/ (pages, POS flow, reports, personnel, members, devices), or when asked to show/prove/screenshot a feature working.
---

# verify-parking

Primary surface: the **web UI** (Nuxt 3) — admin dashboard (`/`, `/personnel`, `/member`,
`/report`, `/device`, …) and the POS kiosk (`/pos`), both backed by the FastAPI API.
Other surfaces exist but are NOT covered here: gate daemons (`daemons/`, need Compass
controllers on TCP), `booth_bridge/` (needs serial relay / RFID reader on the cashier PC),
ARQ workers (receipt/ticket printing). Anything that moves a barrier or prints is hardware.

All helpers live in `.claude/skills/verify-parking/`. Run them from the repo root.

## Launch

```bash
.claude/skills/verify-parking/bin/up.sh
```

From an empty data dir it: creates Postgres (`initdb`) + Redis under
`$STATE=/tmp/verify-parking-<uid>`, runs `alembic upgrade head`, runs `scripts/seed.py`
(users `admin/admin123`, `operator/operator123`; Motor/Mobil tariffs; shifts Pagi/Sore/Malam;
member `Budi Santoso` card `W12345678`; gates `GIN01` (IN) and `GOUT01` (OUT)), marks
`setup_complete=true` (otherwise every page redirects to `/setup`), then starts uvicorn and
`nuxt dev`. **Ready** = it prints `READY web=http://localhost:13000 api=http://localhost:18000 …`
(API detailed health OK for DB+Redis and `/login` renders; first nuxt compile ~20-60 s).

Ports: defaults 55432 / 56379 / 18000 / 13000 (away from the dev stack's
5432/6379/8000/3000). A taken default moves up to the next free port; the chosen ports
are written to `$STATE/ports` and every helper (doctor, sql, down, `lib.mjs`) reads them,
so never pass ports by hand to a running instance. `VERIFY_PG_PORT` / `VERIFY_REDIS_PORT` /
`VERIFY_API_PORT` / `VERIFY_WEB_PORT` pin a port (up.sh fails if it is taken).
Logs: `$STATE/logs/{pg,redis,alembic,seed,api,web}.log`.

Isolation: Postgres/Redis/API/web are private to this instance. **Only one `nuxt dev` per
checkout** (it owns `frontend/.nuxt`): `up.sh` refuses to start if the user's own dev server
from this checkout is running — do not stop theirs; ask, or verify later. `up.sh` also refuses
if any target port is taken or an instance already exists (run `doctor.sh` / `down.sh`).

## Doctor (run first whenever anything looks off)

```bash
.claude/skills/verify-parking/bin/doctor.sh     # exit 0 = worth driving
```

Read-only. Checks: instance marker + same checkout, Postgres, Redis, API/web pids alive,
API port owned by our pid, `/api/health?detailed=true` ok, `/login` renders,
`setup_complete`, admin login, and prints git HEAD (+ `(dirty)`) so you know which code runs.
The API runs **without** `--reload`: after editing `api/`, `down.sh` + `up.sh`. The web runs
`nuxt dev` (hot reload), so `frontend/` edits apply live.

## Drive

Playwright (Chromium) from `frontend/node_modules`, via `bin/lib.mjs`:

```js
import { open, login, shot, toastText, WEB } from '../bin/lib.mjs'
const { b, p } = await open()          // 1440x900, id-ID, Asia/Jakarta; /api/* images routed to the API
await login(p)                          // real /login form; login(p, 'operator', 'operator123')
await p.goto(`${WEB}/personnel`, { waitUntil: 'networkidle' })
await shot(p, 'personnel-01-list')      // -> $EVIDENCE/personnel-01-list.png
const t = await toastText(p, /dihapus/) // wait for a toast whose text matches
await b.close()
```

Stable handles in this app: placeholders on the login form (`Masukkan username`), button
labels (`+ Tambah Pengguna`, `Simpan`, `Export Excel`), `title="Hapus"`/`title="Edit"` icon
buttons in table rows (scope with `p.locator('tr', { hasText: … })`), dialogs via
`getByRole('dialog')`, POS ids (`#pos-cash-amount`, `#pos-manual-reason`,
`form[aria-labelledby=pos-ticket-label] input`), toasts `[data-sonner-toast]`.
UI text is Indonesian. Per-feature recipes: `features/README.md`. Ready-made journeys:

```bash
node .claude/skills/verify-parking/drives/personnel.mjs     # prints PASS personnel / FAIL: …
```

Preconditions the UI cannot create (parking transactions come only from gate hardware) are
inserted with `bin/sql.sh` — that is setup, never the thing being proven:

```bash
.claude/skills/verify-parking/bin/sql.sh -c "select username, is_active from users"
```

`parking_transactions` inserts need `entry_time`, `status`, `is_lost_ticket` (no DB defaults).

## Evidence

Screenshots go to `$EVIDENCE` = `~/Downloads/verify-parking-<YYYY-MM-DD>/` (override
`VERIFY_PARKING_EVIDENCE`); drives also print the toasts and DB values they checked.
Proof standards:
- Drive the real user path (login form, buttons, dialogs). No test-only endpoints, no
  calling the API to fake a click.
- Capture the action and the resulting state (before/after screenshots), not just the end.
- Check side effects in the DB with `bin/sql.sh` (row created/removed, flag flipped),
  alongside what the screen shows.
- Exports: save the download (`p.waitForEvent('download')` → `saveAs` into `$EVIDENCE`) and
  open it (openpyxl / `pdftotext`) — a toast is not proof the file is right.
- Hardware effects (barrier opened, ticket printed) cannot be observed here; say so instead
  of claiming them.

## Cleanup

```bash
.claude/skills/verify-parking/bin/down.sh
```

Stops only what `up.sh` started (recorded pids and their children, Redis by its pid file,
this Postgres data dir) and deletes `$STATE`. Never kills by process name. `$EVIDENCE` is kept.
Run it after every failed attempt too, so ports are free for the next `up.sh`.

## Helpers

| Helper | Use |
|---|---|
| `bin/up.sh` | launch fresh instance, prints READY |
| `bin/doctor.sh` | read-only health check, exit 0 = drivable |
| `bin/down.sh` | teardown, keeps evidence |
| `bin/sql.sh -c "…"` | psql into the instance (preconditions, side effects) |
| `bin/env.sh` | shared ports/paths (sourced by the others) |
| `bin/lib.mjs` | Playwright: `open`, `login`, `shot`, `toastText`, `WEB`, `API`, `EVIDENCE` |
| `drives/*.mjs` | runnable journeys, exit 1 on failure |
