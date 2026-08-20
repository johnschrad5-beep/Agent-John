#!/usr/bin/env bash
# Daily entry point. Alert mode journals what the model would do and sends
# nothing -- no broker connection, no orders. Safe to cron for months before
# anything is wired to live execution.
#
# Usage: ./scripts/daily.sh SPY alert

set -euo pipefail

TICKER="${1:?usage: daily.sh TICKER MODE}"
MODE="${2:?usage: daily.sh TICKER MODE}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"

if [[ "$MODE" != "alert" ]]; then
  echo "daily.sh only supports MODE=alert; got '$MODE'. Use run_execute.py directly for live/dry-run execution." >&2
  exit 1
fi

cd "$REPO_ROOT"
python3 scripts/run_signal.py --ticker "$TICKER"
