#!/usr/bin/env bash
# Start an isolated E-Parking v2 instance for verification:
# fresh Postgres + Redis in $STATE, migrations, demo seed, setup marked complete,
# API (uvicorn) and web (nuxt dev). Prints READY when the UI is usable.
set -euo pipefail
source "$(dirname "$0")/env.sh"

if [[ -f "$STATE/instance" ]]; then
    echo "An instance already exists at $STATE. Run bin/doctor.sh, or bin/down.sh first." >&2
    exit 1
fi
# Default ports that are taken move up to the next free one; a pinned
# (VERIFY_*_PORT) port that is taken is an error, never silently changed.
pick() {  # pick VAR PINNED
    local var=$1 pinned=$2 port=${!1}
    while port_busy "$port"; do
        if [[ -n "$pinned" ]]; then
            echo "$var $port is in use by something this skill did not start." >&2; exit 1
        fi
        port=$((port + 1))
    done
    printf -v "$var" '%s' "$port"
}
pick PG_PORT "${VERIFY_PG_PORT:-}"
pick REDIS_PORT "${VERIFY_REDIS_PORT:-}"
pick API_PORT "${VERIFY_API_PORT:-}"
pick WEB_PORT "${VERIFY_WEB_PORT:-}"
apply_ports
# nuxt dev writes frontend/.nuxt; a second dev server in this checkout would fight over it.
if pgrep -f "$REPO/frontend/node_modules/.bin/nuxt dev" >/dev/null || pgrep -fa "nuxt dev" | grep -q "$REPO/frontend"; then
    echo "A nuxt dev server from this checkout is already running (the user's?). Not starting a second one." >&2
    exit 1
fi

mkdir -p "$STATE/sock" "$STATE/logs" "$EVIDENCE"
echo "$REPO" > "$STATE/instance"
printf 'PG_PORT=%s\nREDIS_PORT=%s\nAPI_PORT=%s\nWEB_PORT=%s\n' \
    "$PG_PORT" "$REDIS_PORT" "$API_PORT" "$WEB_PORT" > "$STATE/ports"

echo "[1/6] Postgres on :$PG_PORT"
initdb -D "$STATE/pg" -U parking --auth=trust >/dev/null
pg_ctl -D "$STATE/pg" -l "$STATE/logs/pg.log" -o "-p $PG_PORT -k $STATE/sock -c listen_addresses=127.0.0.1" start >/dev/null
until pg_isready -h 127.0.0.1 -p "$PG_PORT" -q; do sleep 0.5; done
createdb -h 127.0.0.1 -p "$PG_PORT" -U parking parking

echo "[2/6] Redis on :$REDIS_PORT"
redis-server --port "$REDIS_PORT" --bind 127.0.0.1 --save "" --appendonly no \
    --daemonize yes --dir "$STATE" --pidfile "$STATE/redis.pid" --logfile "$STATE/logs/redis.log"
until redis-cli -p "$REDIS_PORT" ping >/dev/null 2>&1; do sleep 0.2; done

cd "$REPO"
echo "[3/6] Migrations"
.venv/bin/alembic upgrade head >"$STATE/logs/alembic.log" 2>&1

echo "[4/6] Seed (admin/admin123, operator/operator123) + setup_complete"
.venv/bin/python scripts/seed.py >"$STATE/logs/seed.log" 2>&1
# A fresh DB sends every page to /setup until the wizard has run.
.venv/bin/python - >>"$STATE/logs/seed.log" 2>&1 <<'PY'
import asyncio
from api.database import AsyncSessionLocal
from api.app.services.setup import mark_setup_complete
async def main():
    async with AsyncSessionLocal() as db:
        await mark_setup_complete(db, complete=True)
        await db.commit()
asyncio.run(main())
PY

echo "[5/6] API on :$API_PORT"
nohup .venv/bin/uvicorn api.app.main:app --host 127.0.0.1 --port "$API_PORT" \
    >"$STATE/logs/api.log" 2>&1 &
echo $! > "$STATE/api.pid"

echo "[6/6] Web (nuxt dev) on :$WEB_PORT"
cd "$REPO/frontend"
nohup node_modules/.bin/nuxt dev --port "$WEB_PORT" --host 127.0.0.1 \
    >"$STATE/logs/web.log" 2>&1 &
echo $! > "$STATE/web.pid"

# Ready = the API answers with DB and Redis OK, and the login page renders
# (first nuxt compile takes ~20-60 s).
for _ in $(seq 1 180); do
    if curl -fsS "$API_URL/api/health?detailed=true" 2>/dev/null | grep -q '"status":"ok"' \
        && curl -fsS -o /dev/null "$WEB_URL/login" 2>/dev/null; then
        echo "READY  web=$WEB_URL  api=$API_URL  state=$STATE  evidence=$EVIDENCE"
        exit 0
    fi
    sleep 1
done
echo "Not ready after 180 s. See $STATE/logs/{api,web}.log" >&2
exit 1
