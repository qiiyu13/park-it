# Shared settings for the verify-parking helpers. Sourced, not executed.
# Every value can be overridden from the environment before calling a helper.

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
STATE="${VERIFY_PARKING_STATE:-/tmp/verify-parking-$(id -u)}"
EVIDENCE="${VERIFY_PARKING_EVIDENCE:-$HOME/Downloads/verify-parking-$(date +%F)}"

# Ports chosen away from the repo defaults (5432/6379/8000/3000) so a developer's
# own `scripts/dev-start.sh` stack and this instance never collide. up.sh moves a
# default port up if it is taken and records the result in $STATE/ports; every
# helper then uses the running instance's ports. VERIFY_*_PORT pins a port.
PG_PORT=55432 REDIS_PORT=56379 API_PORT=18000 WEB_PORT=13000
# shellcheck disable=SC1091
[[ -f "$STATE/ports" ]] && source "$STATE/ports"
PG_PORT="${VERIFY_PG_PORT:-$PG_PORT}"
REDIS_PORT="${VERIFY_REDIS_PORT:-$REDIS_PORT}"
API_PORT="${VERIFY_API_PORT:-$API_PORT}"
WEB_PORT="${VERIFY_WEB_PORT:-$WEB_PORT}"

apply_ports() {
    API_URL="http://localhost:$API_PORT"
    WEB_URL="http://localhost:$WEB_PORT"
    # Settings the API reads (pydantic: env beats .env). DB/Redis point at this
    # instance only; JWT_SECRET etc. still come from the repo .env.
    export DB_HOST=127.0.0.1 DB_PORT="$PG_PORT" DB_NAME=parking DB_USER=parking DB_PASSWORD=
    export REDIS_HOST=127.0.0.1 REDIS_PORT="$REDIS_PORT" REDIS_PASSWORD=
    export APP_ENV=development
    export CORS_ORIGINS="$WEB_URL,http://127.0.0.1:$WEB_PORT"
    export NUXT_PUBLIC_API_BASE_URL="$API_URL"
    export NUXT_PUBLIC_WS_BASE_URL="ws://localhost:$API_PORT"
}
apply_ports

port_busy() { ss -ltn "sport = :$1" | grep -q LISTEN; }
