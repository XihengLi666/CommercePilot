#!/bin/sh
set -eu

pg_bin="${COMMERCEPILOT_PG_BIN:-$(brew --prefix postgresql@18)/bin}"
state=".commercepilot/retail"
data="$state/pgdata"
socket="/tmp/commercepilot-retail-$(id -u)"
port=55433
role="$(id -un)"

case "${1:-}" in
    start)
        umask 077
        mkdir -p "$state"
        if [ ! -e "$socket" ]; then
            mkdir -m 700 "$socket"
        fi
        if [ -L "$socket" ] || [ "$(stat -f '%u:%Lp' "$socket")" != "$(id -u):700" ]; then
            echo "PostgreSQL socket directory must be private: $socket" >&2
            exit 1
        fi
        if [ ! -f "$data/PG_VERSION" ]; then
            "$pg_bin/initdb" -D "$data" --username="$role" --encoding=UTF8 \
                --locale=C --auth-local=trust --auth-host=scram-sha-256
        fi
        if ! "$pg_bin/pg_ctl" -D "$data" status >/dev/null; then
            # Match initdb's locale even when the login shell has no locale variables.
            LC_ALL=C "$pg_bin/pg_ctl" -D "$data" -l "$state/postgres.log" -w \
                -o "-h '' -k $socket -p $port -c shared_buffers=32MB -c max_connections=12" start
        fi
        exists="$("$pg_bin/psql" -X -h "$socket" -p "$port" -U "$role" -d postgres -Atc \
            "SELECT 1 FROM pg_database WHERE datname = 'commercepilot_retail'")"
        if [ "$exists" != 1 ]; then
            "$pg_bin/createdb" -h "$socket" -p "$port" -U "$role" commercepilot_retail
        fi
        printf 'PostgreSQL socket: %s (port %s)\n' "$socket" "$port"
        ;;
    stop)
        "$pg_bin/pg_ctl" -D "$data" -m fast -w stop
        ;;
    status)
        "$pg_bin/pg_ctl" -D "$data" status
        ;;
    *)
        echo "Usage: sh scripts/retail-db.sh {start|stop|status}" >&2
        exit 2
        ;;
esac
