#!/usr/bin/env bash
# psql into the verify instance. Use for preconditions the UI cannot create
# (e.g. a parking transaction, which only gate hardware creates) and for
# checking side effects. Usage: bin/sql.sh -c "select ..."   or   bin/sql.sh < file.sql
set -euo pipefail
source "$(dirname "$0")/env.sh"
exec psql -h 127.0.0.1 -p "$PG_PORT" -U parking -d parking -v ON_ERROR_STOP=1 -At "$@"
