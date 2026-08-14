#!/usr/bin/env python3
"""Verify the paper ledger is internally consistent and matches the order journal.
On any mismatch this is an integrity fault: something wrote state that the ledger
can't explain, and continuing to trade on top of an unexplained ledger is worse
than stopping. Engages the kill switch automatically unless --no-halt is passed.

Exit codes: 0 = consistent, 1 = error, 4 = integrity fault.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lib import jsonl  # noqa: E402
from run_execute import engage_halt  # noqa: E402

EPSILON = 1e-6


def reconcile(ticker, price, account_path, orders_log):
    faults = []

    if not os.path.exists(account_path):
        return ["no paper account file found -- nothing to reconcile"], {}

    with open(account_path) as f:
        account = json.load(f)

    cash = account["starting_equity"]
    shares = 0.0
    for i, entry in enumerate(account["history"]):
        cash -= entry["shares_delta"] * entry["price"]
        shares += entry["shares_delta"]
        if abs(cash - entry["cash_after"]) > EPSILON:
            faults.append(
                f"history[{i}] order {entry['order_id']}: replayed cash {cash:.6f} "
                f"!= recorded cash_after {entry['cash_after']:.6f}"
            )
        if abs(shares - entry["shares_after"]) > EPSILON:
            faults.append(
                f"history[{i}] order {entry['order_id']}: replayed shares {shares:.6f} "
                f"!= recorded shares_after {entry['shares_after']:.6f}"
            )

    if abs(cash - account["cash"]) > EPSILON:
        faults.append(f"replayed final cash {cash:.6f} != account cash {account['cash']:.6f}")
    if abs(shares - account["shares"]) > EPSILON:
        faults.append(f"replayed final shares {shares:.6f} != account shares {account['shares']:.6f}")

    filled_orders = [
        o for o in jsonl.read_all(orders_log)
        if o["ticker"] == ticker.upper() and o["mode"] == "paper" and o["status"] == "filled"
    ]
    filled_ids = {o["order_id"] for o in filled_orders}
    history_ids = {h["order_id"] for h in account["history"]}

    for order_id in filled_ids - history_ids:
        faults.append(f"order {order_id} is 'filled' in {orders_log} but missing from ledger history")
    for order_id in history_ids - filled_ids:
        faults.append(f"ledger history has order {order_id} with no matching 'filled' order record")

    for order in filled_orders:
        entry = next((h for h in account["history"] if h["order_id"] == order["order_id"]), None)
        if entry and abs(entry["shares_delta"] - order.get("shares_delta", entry["shares_delta"])) > EPSILON:
            faults.append(
                f"order {order['order_id']}: ledger shares_delta {entry['shares_delta']:.6f} "
                f"!= order record shares_delta {order.get('shares_delta')}"
            )

    summary = {
        "ticker": ticker.upper(),
        "shares": account["shares"],
        "cash": account["cash"],
        "equity_at_price": account["cash"] + account["shares"] * price if price else None,
    }
    return faults, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--price", type=float, default=None)
    parser.add_argument("--paper-account", default="state/paper_account.json")
    parser.add_argument("--orders-log", default="logs/orders.jsonl")
    parser.add_argument("--halt-file", default="state/HALT")
    parser.add_argument("--no-halt", action="store_true")
    args = parser.parse_args()

    try:
        faults, summary = reconcile(args.ticker, args.price, args.paper_account, args.orders_log)
    except Exception as e:
        print(f"reconcile error: {e}", file=sys.stderr)
        return 1

    if not faults:
        print(f"reconcile ok: {summary}")
        return 0

    print("RECONCILIATION FAULT:", file=sys.stderr)
    for fault in faults:
        print(f"  - {fault}", file=sys.stderr)

    if args.no_halt:
        print("(--no-halt: kill switch not engaged)", file=sys.stderr)
    else:
        engage_halt(args.halt_file, f"reconciliation fault for {args.ticker}: {faults[0]}")
        print(f"kill switch engaged: {args.halt_file}", file=sys.stderr)

    return 4


if __name__ == "__main__":
    sys.exit(main())
