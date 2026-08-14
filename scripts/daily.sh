#!/usr/bin/env bash
# Daily driver: signal, then alert or paper execution + reconciliation.
# Takes an flock so an overlapping cron fire exits cleanly instead of racing.
# Deliberately no `set -e`: exit codes from run_signal.py/run_execute.py are
# meaningful (see RUNBOOK.md) and are propagated explicitly, not treated as
# shell errors.
set -uo pipefail

TICKER="${1:?usage: daily.sh TICKER alert|paper [PRICE]}"
MODE="${2:?usage: daily.sh TICKER alert|paper [PRICE]}"
PRICE="${3:-}"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

exec 200>"state/.daily.lock"
if ! flock -n 200; then
    echo "daily.sh: another run is already in progress, exiting" >&2
    exit 0
fi

python3 run_signal.py --ticker "$TICKER"
signal_status=$?
if [ "$signal_status" -ne 0 ]; then
    exit "$signal_status"
fi

case "$MODE" in
    alert)
        python3 run_execute.py --ticker "$TICKER" --mode alert
        exit $?
        ;;
    paper)
        if [ -z "$PRICE" ]; then
            echo "daily.sh: paper mode requires a PRICE argument" >&2
            exit 1
        fi
        python3 run_execute.py --ticker "$TICKER" --mode paper --price "$PRICE"
        exec_status=$?
        python3 scripts/reconcile.py --ticker "$TICKER" --price "$PRICE"
        reconcile_status=$?
        if [ "$exec_status" -ne 0 ]; then
            exit "$exec_status"
        fi
        exit "$reconcile_status"
        ;;
    *)
        echo "daily.sh: unsupported mode '$MODE' (use alert or paper)" >&2
        exit 1
        ;;
esac
