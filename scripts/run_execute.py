#!/usr/bin/env python3
"""Gates the latest journaled signal through order_constraints and, in live
mode, submits the resulting order to Robinhood.

Requires scripts/run_signal.py to have journaled a signal for --ticker
first. --account must match the authenticated account number, or the run
aborts before building any order. Live submissions require typing 'y' at
an interactive confirmation prompt in addition to passing every constraint
rule -- there is no unattended live mode.

Usage:
    python3 scripts/run_execute.py --ticker SPY --mode dry-run --account 429478563
    python3 scripts/run_execute.py --ticker SPY --mode live --account 429478563
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.broker import RobinhoodBroker  # noqa: E402
from src.config import load_constraint_config, load_risk_limits  # noqa: E402
from src.execution import ExecutionError, execute  # noqa: E402
from src.state_store import SignalJournal, StateStore  # noqa: E402

from order_constraints import Verdict  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--mode", choices=["dry-run", "live"], required=True)
    parser.add_argument("--account", required=True, help="expected Robinhood account number, as a safety check")
    args = parser.parse_args(argv)

    broker = RobinhoodBroker()
    store = StateStore()
    journal = SignalJournal()

    confirm = input if args.mode == "live" else None

    try:
        decision = execute(
            ticker=args.ticker,
            broker=broker,
            store=store,
            journal=journal,
            constraint_config=load_constraint_config(),
            risk_limits=load_risk_limits(),
            mode=args.mode,
            expected_account_number=args.account,
            confirm=confirm,
        )
    except ExecutionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if decision is None or decision.verdict is Verdict.REJECTED:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
