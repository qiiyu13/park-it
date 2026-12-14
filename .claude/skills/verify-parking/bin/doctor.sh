#!/usr/bin/env bash
# Read-only: is the verify-parking instance worth driving? Exit 0 = yes.
set -uo pipefail
source "$(dirname "$0")/env.sh"

fail=0
check() { if eval "$2" >/dev/null 2>&1; then echo "ok    $1"; else echo "FAIL  $1"; fail=1; fi; }

check "instance marker at $STATE" "[[ -f $STATE/instance ]]"
check "instance is from this checkout ($REPO)" "[[ \$(cat $STATE/instance) == $REPO ]]"
check "postgres :$PG_PORT accepts connections" "pg_isready -h 127.0.0.1 -p $PG_PORT -q"
check "redis :$REDIS_PORT answers" "redis-cli -p $REDIS_PORT ping"
check "api pid alive" "kill -0 \$(cat $STATE/api.pid)"
check "web pid alive" "kill -0 \$(cat $STATE/web.pid)"
check "api :$API_PORT owned by our pid" "ss -ltnp 'sport = :$API_PORT' | grep -q \"pid=\$(cat $STATE/api.pid)\""
check "api health ok (db + redis)" "curl -fsS '$API_URL/api/health?detailed=true' | grep -q '\"status\":\"ok\"'"
check "web /login renders" "curl -fsS -o /dev/null $WEB_URL/login"
check "setup_complete (no /setup redirect)" "curl -fsS $API_URL/api/setup/state | grep -q '\"setup_complete\":true'"
check "admin login works" "curl -fsS -X POST -H 'Content-Type: application/json' -d '{\"username\":\"admin\",\"password\":\"admin123\"}' $API_URL/api/auth/login"
echo "git HEAD: $(git -C "$REPO" rev-parse --short HEAD) $(git -C "$REPO" status --porcelain | grep -q . && echo '(dirty)')"
exit $fail
