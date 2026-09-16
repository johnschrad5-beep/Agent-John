#!/usr/bin/env python3
"""Gates the latest journaled signal through order_constraints and, in live
mode, submits the resulting order to Robinhood.

Deliberately knows nothing about how the signal was produced: it imports no
model code and computes no weight, probability or price target. It reads a
journaled signal and checks arithmetic bounds on it. See INVARIANTS.md.

Before any broker call is made, two things must hold:

  * state/HALT must be absent (scripts/halt.py status), and
  * guardrails.json must pin the current config (scripts/pin_config.py).

Requires scripts/run_signal.py to have journaled a signal for --ticker
first. --account must match the authenticated account number, or the run
aborts before building any order. Live submissions require typing 'y' at
an interactive confirmation prompt in addition to passing every constraint
rule -- there is no unattended live mode.

Every decision and every submission attempt is appended to
journal/orders.jsonl, stamped with the config hash and git revision in force.
Any broker exception engages state/HALT rather than being retried.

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
from src.config import (  # noqa: E402
    ConfigPinError,
    load_constraint_config,
    load_risk_limits,
    verify_config_pin,
)
from src.execution import BrokerCallError, ExecutionError, HaltedError, execute  # noqa: E402
from src.killswitch import read_halt  # noqa: E402
from src.paths import HALT_PATH, PIN_PATH  # noqa: E402
from src.state_store import OrderJournal, SignalJournal, StateStore  # noqa: E402

from order_constraints import Verdict  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--mode", choices=["dry-run", "live"], required=True)
    parser.add_argument("--account", required=True, help="expected Robinhood account number, as a safety check")
    args = parser.parse_args(argv)

    store = StateStore()
    journal = SignalJournal()
    order_journal = OrderJournal()

    confirm = input if args.mode == "live" else None

    # Checked here, before RobinhoodBroker() authenticates: a halted or
    # unpinned system must not even open a broker session. execute() checks
    # both again on the objects it is handed.
    halt = read_halt(HALT_PATH)
    if halt is not None:
        print(f"HALTED: {halt.describe()}", file=sys.stderr)
        print("Investigate, then: python3 scripts/halt.py clear", file=sys.stderr)
        return 2
    try:
        verify_config_pin(PIN_PATH)
    except ConfigPinError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    try:
        broker = RobinhoodBroker()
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
            order_journal=order_journal,
        )
    except HaltedError as exc:
        print(f"HALTED: {exc}", file=sys.stderr)
        return 2
    except BrokerCallError as exc:
        print(f"BROKER ERROR (system halted): {exc}", file=sys.stderr)
        return 3
    except ExecutionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if decision is None or decision.verdict is Verdict.REJECTED:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
