#!/usr/bin/env python3
"""Read the latest journaled signal, run it through guardrails, and dispatch to a
broker. This file has no judgment: it does not compute weights, prices, or
probabilities -- it only checks bounds and moves numbers that already exist.

Exit codes: 0 = traded or correctly did nothing, 1 = error, 2 = insufficient data
(no signal to act on), 3 = blocked by guardrail or halt, 4 = reconciliation/broker
fault, kill switch engaged.
"""
import argparse
import json
import os
import sys
import traceback
import uuid
from datetime import datetime, timezone

from lib import config as config_lib
from lib import gitinfo, guardrails, jsonl
from lib.broker import LiveBroker, PaperBroker

HALT_PATH_DEFAULT = "state/HALT"


def read_halt(path):
    if not os.path.exists(path):
        return False, None
    with open(path) as f:
        return True, f.read().strip()


def engage_halt(path, reason):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        f.write(reason + "\n")


def latest_signal(signals_log, ticker):
    return jsonl.last_matching(signals_log, lambda r: r["ticker"] == ticker.upper())


def orders_today(orders_log, ticker, now):
    today = now.date().isoformat()
    return [
        o for o in jsonl.read_all(orders_log)
        if o["ticker"] == ticker.upper()
        and o["timestamp"].startswith(today)
        and o["status"] != "blocked"
    ]


def build_context(mode, ticker, price, paper_account_path, starting_equity, halted, now, orders):
    if mode == "paper":
        broker = PaperBroker(paper_account_path, ticker, starting_equity)
        equity = broker.equity(price)
        current_weight = broker.current_weight(price)
    else:
        # alert (and live, pre-fill) read the paper ledger if present, read-only,
        # so guardrails see a realistic position without alert mode creating state.
        broker = None
        equity = starting_equity
        current_weight = 0.0
        if os.path.exists(paper_account_path):
            with open(paper_account_path) as f:
                account = json.load(f)
            reference_price = price if price is not None else None
            if reference_price:
                equity = account["cash"] + account["shares"] * reference_price
                current_weight = (account["shares"] * reference_price) / equity if equity > 0 else 0.0

    return broker, {
        "now": now,
        "halted": halted,
        "current_price": price,
        "equity": equity,
        "current_weight": current_weight,
        "orders_today": orders,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--mode", required=True, choices=["alert", "paper", "live"])
    parser.add_argument("--price", type=float, default=None)
    parser.add_argument("--config", default=config_lib.DEFAULT_PATH)
    parser.add_argument("--guardrails", default="guardrails.json")
    parser.add_argument("--signals-log", default="logs/signals.jsonl")
    parser.add_argument("--orders-log", default="logs/orders.jsonl")
    parser.add_argument("--halt-file", default=HALT_PATH_DEFAULT)
    parser.add_argument("--paper-account", default="state/paper_account.json")
    args = parser.parse_args()

    if args.mode in ("paper", "live") and args.price is None:
        parser.error(f"--price is required for --mode {args.mode}")

    now = datetime.now(timezone.utc)

    try:
        cfg = config_lib.load(args.config)
        config_hash = config_lib.content_hash(args.config)
        with open(args.guardrails) as f:
            guardrails_cfg = json.load(f)
    except Exception:
        traceback.print_exc()
        return 1

    halted, halt_reason = read_halt(args.halt_file)

    signal = latest_signal(args.signals_log, args.ticker)
    if signal is None:
        print(f"no signal found for {args.ticker} in {args.signals_log}", file=sys.stderr)
        jsonl.append(args.orders_log, {
            "order_id": str(uuid.uuid4()),
            "timestamp": now.isoformat(),
            "ticker": args.ticker.upper(),
            "signal_id": None,
            "mode": args.mode,
            "status": "blocked",
            "failures": ["missing_signal"],
            "warnings": [],
            "caps_applied": [],
            "config_hash": config_hash,
            "git_revision": gitinfo.revision(),
        })
        return 2

    orders = orders_today(args.orders_log, args.ticker, now)
    broker, context = build_context(
        args.mode, args.ticker, args.price, args.paper_account,
        cfg["paper"]["starting_equity"], halted, now, orders,
    )

    decision = guardrails.evaluate(signal, context, guardrails_cfg, config_hash)

    order_id = str(uuid.uuid4())
    record = {
        "order_id": order_id,
        "timestamp": now.isoformat(),
        "ticker": args.ticker.upper(),
        "signal_id": signal["signal_id"],
        "mode": args.mode,
        "price_used": args.price,
        "weight_change_requested": decision.weight_change_requested,
        "weight_change_approved": decision.weight_change_approved,
        "notional_approved": decision.notional_approved,
        "failures": decision.failures,
        "warnings": decision.warnings,
        "caps_applied": decision.caps_applied,
        "config_hash": config_hash,
        "git_revision": gitinfo.revision(),
    }

    if halted:
        record["halt_reason"] = halt_reason

    if not decision.approved:
        record["status"] = "blocked"
        jsonl.append(args.orders_log, record)
        print(f"blocked: {decision.failures}", file=sys.stderr)
        return 3

    if abs(decision.weight_change_approved) == 0.0:
        record["status"] = "no_trade"
        jsonl.append(args.orders_log, record)
        print("approved but zero-sized after caps; nothing to trade")
        return 0

    if args.mode == "alert":
        record["status"] = "journaled"
        jsonl.append(args.orders_log, record)
        print(
            f"[alert] {record['ticker']} weight_change={decision.weight_change_approved:.4f} "
            f"notional={decision.notional_approved:.2f}"
        )
        return 0

    if args.mode == "paper":
        try:
            shares_delta = broker.fill(order_id, args.price, decision.weight_change_approved)
        except Exception as e:
            engage_halt(args.halt_file, f"broker exception during paper fill for {args.ticker}: {e}")
            record["status"] = "error"
            record["failures"].append(str(e))
            jsonl.append(args.orders_log, record)
            traceback.print_exc()
            return 4
        record["status"] = "filled"
        record["shares_delta"] = shares_delta
        jsonl.append(args.orders_log, record)
        print(
            f"[paper] {record['ticker']} shares_delta={shares_delta:.4f} "
            f"notional={decision.notional_approved:.2f}"
        )
        return 0

    # mode == "live"
    try:
        LiveBroker().submit_order(
            ticker=args.ticker, weight_change=decision.weight_change_approved, price=args.price,
        )
    except Exception as e:
        engage_halt(args.halt_file, f"broker exception during live order for {args.ticker}: {e}")
        record["status"] = "error"
        record["failures"].append(str(e))
        jsonl.append(args.orders_log, record)
        traceback.print_exc()
        return 4

    record["status"] = "filled"
    jsonl.append(args.orders_log, record)
    return 0


if __name__ == "__main__":
    sys.exit(main())
