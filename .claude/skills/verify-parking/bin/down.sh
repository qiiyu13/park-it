#!/usr/bin/env bash
# Tear down only what bin/up.sh started (by recorded pid / data dir).
# Evidence in $EVIDENCE is never touched.
set -uo pipefail
source "$(dirname "$0")/env.sh"

[[ -f "$STATE/instance" ]] || { echo "No instance at $STATE"; exit 0; }

stop_tree() {  # the pid and its children (nuxt dev / uvicorn spawn workers)
    local pid; pid=$(cat "$1" 2>/dev/null) || return 0
    kill -0 "$pid" 2>/dev/null || return 0
    pkill -TERM -P "$pid" 2>/dev/null; kill -TERM "$pid" 2>/dev/null
    for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || return 0; sleep 0.25; done
    pkill -KILL -P "$pid" 2>/dev/null; kill -KILL "$pid" 2>/dev/null
}
stop_tree "$STATE/web.pid"
stop_tree "$STATE/api.pid"
stop_tree "$STATE/redis.pid"  # by our pid file, never by port: a port may belong to someone else
[[ -d "$STATE/pg" ]] && pg_ctl -D "$STATE/pg" stop -m fast >/dev/null 2>&1 || true

rm -rf "$STATE"
echo "Instance removed. Evidence kept in $EVIDENCE"
