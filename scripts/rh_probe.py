#!/usr/bin/env python3
"""Verifies the Robinhood connection end to end without placing anything.

Read-only: account profile, quote, current position. Then builds one sample
order and runs it through the order_constraints pipeline to get a review
decision -- this exercises the same gating logic run_execute.py uses, but
the order is never submitted to the broker.

Usage:
    python3 scripts/rh_probe.py --account 429478563 --ticker SPY
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from order_constraints import Action, AccountState, MarketState, OrderRequest, evaluate_order  # noqa: E402
from src.broker import RobinhoodBroker  # noqa: E402
from src.config import load_constraint_config, load_risk_limits  # noqa: E402
from src.state_store import StateStore  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--account", required=True, help="expected Robinhood account number, as a safety check")
    parser.add_argument("--ticker", required=True)
    args = parser.parse_args(argv)

    print(f"connecting to Robinhood...")
    broker = RobinhoodBroker()

    account_number = broker.get_account_number()
    print(f"account number      : {account_number}")
    if account_number != args.account:
        print(
            f"ERROR: authenticated account {account_number!r} does not match --account {args.account!r}; aborting",
            file=sys.stderr,
        )
        return 1

    price, quote_time = broker.get_quote(args.ticker)
    print(f"quote                : {args.ticker} @ {price} (as of {quote_time.isoformat()})")

    quantity = broker.get_position_quantity(args.ticker)
    print(f"current position     : {quantity} shares")

    now = datetime.now(timezone.utc)
    store = StateStore()
    account_state = store.get_account_state(args.ticker, quantity=quantity, risk_limits=load_risk_limits(), now=now)

    sample_order = OrderRequest(
        symbol=args.ticker,
        action=Action.OPEN if quantity == 0 else Action.ADD,
        quantity=1.0,
        price=price,
        notional=price,
    )
    market = MarketState(quote_price=price, quote_time=quote_time, now=now)
    decision = evaluate_order(sample_order, account_state, market, load_constraint_config())

    print()
    print("--- sample order review (nothing submitted) ---")
    print(f"order    : {sample_order.action.value} {sample_order.quantity} {sample_order.symbol} @ {sample_order.price}")
    print(f"verdict  : {decision.verdict.value}")
    print(f"rule     : {decision.rule}")
    print(f"reason   : {decision.reason}")
    print()
    print("probe complete. no orders were placed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
