"""Turns a journaled signal + live broker state into a gated order, and
(optionally) submits it. Kept separate from scripts/run_execute.py so it can
be unit tested against a fake broker without touching robin_stocks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from order_constraints import (
    Action,
    ConstraintConfig,
    Decision,
    MarketState,
    OrderRequest,
    Verdict,
    evaluate_order,
)

from .broker import BrokerClient
from .state_store import SignalJournal, StateStore


class ExecutionError(Exception):
    """Raised for conditions that must stop execution before any order is built."""


def build_candidate_order(
    ticker: str,
    price: float,
    quantity: float,
    position_meta: dict | None,
    signal: dict,
    risk_limits: dict,
) -> tuple[OrderRequest | None, str | None]:
    """Returns (order, side) or (None, None) if already at target exposure.

    A stop-loss (position down more than stop_loss_pct from its recorded
    entry price) always takes priority over the model's target exposure and
    closes the full position.
    """
    entry_price = position_meta.get("entry_price") if position_meta else None
    if quantity > 0 and entry_price:
        drawdown = (entry_price - price) / entry_price
        if drawdown >= risk_limits["stop_loss_pct"]:
            order = OrderRequest(
                symbol=ticker,
                action=Action.STOP,
                quantity=quantity,
                price=price,
                notional=quantity * price,
                is_stop_loss=True,
            )
            return order, "sell"

    target_notional = signal["target_exposure"] * risk_limits["strategy_capital"]
    current_notional = quantity * price
    delta_notional = target_notional - current_notional

    if abs(delta_notional) < risk_limits["min_trade_notional"]:
        return None, None

    if delta_notional > 0:
        action = Action.ADD if quantity > 0 else Action.OPEN
        trade_notional = delta_notional
        side = "buy"
    else:
        trade_notional = min(abs(delta_notional), current_notional)
        action = Action.CLOSE if trade_notional >= current_notional - 1e-9 else Action.REDUCE
        side = "sell"

    trade_qty = trade_notional / price
    order = OrderRequest(symbol=ticker, action=action, quantity=trade_qty, price=price, notional=trade_notional)
    return order, side


def latest_signal_for(journal: SignalJournal, ticker: str) -> dict | None:
    for entry in reversed(journal.read_all()):
        if entry.get("ticker") == ticker:
            return entry
    return None


def execute(
    ticker: str,
    broker: BrokerClient,
    store: StateStore,
    journal: SignalJournal,
    constraint_config: ConstraintConfig,
    risk_limits: dict,
    mode: str,
    expected_account_number: str,
    confirm: Callable[[str], str] | None = None,
    now: datetime | None = None,
) -> Decision | None:
    if mode not in ("dry-run", "live"):
        raise ValueError(f"mode must be 'dry-run' or 'live', got {mode!r}")
    now = now or datetime.now(timezone.utc)

    account_number = broker.get_account_number()
    if account_number != expected_account_number:
        raise ExecutionError(
            f"authenticated account {account_number!r} does not match --account {expected_account_number!r}; aborting"
        )

    signal = latest_signal_for(journal, ticker)
    if signal is None:
        raise ExecutionError(f"no journaled signal for {ticker!r}; run scripts/run_signal.py first")

    price, quote_time = broker.get_quote(ticker)
    quantity = broker.get_position_quantity(ticker)
    position_meta = store.get_position_meta(ticker)

    order, side = build_candidate_order(ticker, price, quantity, position_meta, signal, risk_limits)
    if order is None:
        print(f"{ticker}: already at target exposure ({signal['target_exposure']:.2f}); nothing to do")
        return None

    account_state = store.get_account_state(ticker, quantity=quantity, risk_limits=risk_limits, now=now)
    market = MarketState(quote_price=price, quote_time=quote_time, now=now)
    decision = evaluate_order(order, account_state, market, constraint_config)

    print(f"proposed order : {side} {decision.order.quantity:.4f} {ticker} @ {price} ({order.action.value})")
    print(f"verdict         : {decision.verdict.value} ({decision.rule})")
    print(f"reason          : {decision.reason}")

    if decision.verdict is Verdict.REJECTED:
        print("order rejected: nothing submitted")
        return decision

    if mode == "dry-run":
        print("dry-run: order approved but not submitted")
        return decision

    if confirm is not None:
        answer = confirm(
            f"Submit LIVE order: {side} {decision.order.quantity:.4f} {ticker} @ ~{price} "
            f"on account {account_number}? [y/N] "
        )
        if answer.strip().lower() != "y":
            print("live submission cancelled by operator")
            return decision

    response = broker.submit_market_order(ticker, side, decision.order.quantity, account_number)
    print(f"submitted: {response}")

    if order.action is Action.STOP:
        store.record_stop_out(ticker, now=now)
    elif order.action is Action.CLOSE:
        store.record_position_closed(ticker)
    else:
        is_new_position = order.action is Action.OPEN
        store.record_order_filled(
            ticker,
            decision.order.notional,
            is_new_position=is_new_position,
            price=price if is_new_position else None,
            now=now,
        )

    return decision
