"""Turns a journaled signal + live broker state into a gated order, and
(optionally) submits it. Kept separate from scripts/run_execute.py so it can
be unit tested against a fake broker without touching robin_stocks.

This module, and everything it imports, deliberately knows nothing about how a
signal was produced: it never imports src.regime_model, src.backtest or
src.data, and never computes a weight, probability or price target. All
judgment lives upstream in scripts/run_signal.py; this half only reads a
journaled signal and checks arithmetic bounds on it. That split is what makes
it safe to schedule -- the part that can be wrong is not the part that acts.
See INVARIANTS.md.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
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
from .config import ConfigPinError, verify_config_pin
from .killswitch import engage_halt, read_halt
from .paths import HALT_PATH, PIN_PATH
from .provenance import git_revision, is_dirty
from .state_store import OrderJournal, SignalJournal, StateStore


class ExecutionError(Exception):
    """Raised for conditions that must stop execution before any order is built."""


class HaltedError(ExecutionError):
    """Raised when the kill switch is engaged. No broker call is made."""


class BrokerCallError(ExecutionError):
    """Raised when a broker call fails. The kill switch is engaged first."""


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


def _broker_call(what: str, fn: Callable, *args, halt_path: Path, now: datetime | None = None):
    """Runs a read-only broker call, engaging the kill switch on any exception.

    Broker exceptions halt rather than retry: a failing broker means the
    system's picture of the account is unreliable, and acting on an unreliable
    picture is worse than stopping for a human.
    """
    try:
        return fn(*args)
    except Exception as exc:
        reason = f"broker call {what} raised {type(exc).__name__}: {exc}"
        try:
            engage_halt(reason, path=halt_path, now=now)
        except OSError as halt_exc:
            raise BrokerCallError(
                f"{reason}. WARNING: the kill switch could not be written "
                f"({halt_exc}) -- halt the system by hand before the next run."
            ) from exc
        raise BrokerCallError(f"{reason}. Kill switch engaged; nothing was submitted.") from exc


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
    order_journal: OrderJournal | None = None,
    halt_path: Path | None = None,
    pin_path: Path | None = None,
) -> Decision | None:
    if mode not in ("dry-run", "live"):
        raise ValueError(f"mode must be 'dry-run' or 'live', got {mode!r}")
    now = now or datetime.now(timezone.utc)
    # Resolved here rather than as default arguments so the module-level
    # defaults stay overridable (tests must not touch the real HALT, pin or
    # journals -- see tests/conftest.py).
    halt_path = Path(halt_path) if halt_path is not None else HALT_PATH
    pin_path = Path(pin_path) if pin_path is not None else PIN_PATH
    order_journal = order_journal if order_journal is not None else OrderJournal()

    # Rule 0, before anything else: if the kill switch is set, no other check
    # matters and no broker call happens.
    halt = read_halt(halt_path)
    if halt is not None:
        raise HaltedError(
            f"kill switch engaged: {halt.describe()}. Nothing was submitted and no broker "
            f"call was made. Investigate, then: python3 scripts/halt.py clear"
        )

    # A config change is inert until deliberately pinned.
    try:
        verify_config_pin(pin_path)
    except ConfigPinError as exc:
        raise ExecutionError(str(exc)) from exc

    account_number = _broker_call(
        "get_account_number()", broker.get_account_number, halt_path=halt_path, now=now
    )
    if account_number != expected_account_number:
        raise ExecutionError(
            f"authenticated account {account_number!r} does not match --account {expected_account_number!r}; aborting"
        )

    signal = latest_signal_for(journal, ticker)
    if signal is None:
        raise ExecutionError(f"no journaled signal for {ticker!r}; run scripts/run_signal.py first")

    price, quote_time = _broker_call(
        f"get_quote({ticker!r})", broker.get_quote, ticker, halt_path=halt_path, now=now
    )
    quantity = _broker_call(
        f"get_position_quantity({ticker!r})",
        broker.get_position_quantity,
        ticker,
        halt_path=halt_path,
        now=now,
    )
    position_meta = store.get_position_meta(ticker)

    order, side = build_candidate_order(ticker, price, quantity, position_meta, signal, risk_limits)
    if order is None:
        print(f"{ticker}: already at target exposure ({signal['target_exposure']:.2f}); nothing to do")
        return None

    account_state = store.get_account_state(ticker, quantity=quantity, risk_limits=risk_limits, now=now)
    market = MarketState(quote_price=price, quote_time=quote_time, now=now)
    decision = evaluate_order(order, account_state, market, constraint_config)

    order_journal.record_decision(ticker, decision, side=side, mode=mode, now=now)

    print(f"proposed order : {side} {decision.order.quantity:.4f} {ticker} @ {price} ({order.action.value})")
    print(f"verdict         : {decision.verdict.value} ({decision.rule})")
    print(f"reason          : {decision.reason}")

    if decision.verdict is Verdict.REJECTED:
        print("order rejected: nothing submitted")
        return decision

    if mode == "dry-run":
        print("dry-run: order approved but not submitted")
        return decision

    revision = git_revision()
    if is_dirty(revision):
        print(
            f"WARNING: git revision is {revision}. This order will not be reproducible "
            "from the journal alone -- commit or stash your changes."
        )

    if confirm is not None:
        answer = confirm(
            f"Submit LIVE order: {side} {decision.order.quantity:.4f} {ticker} @ ~{price} "
            f"on account {account_number}? [y/N] "
        )
        if answer.strip().lower() != "y":
            print("live submission cancelled by operator")
            order_journal.record_submission(ticker, decision, side=side, outcome="cancelled", now=now)
            return decision

    # The confirmation prompt can sit for a long time, and a human may have
    # halted the system while it waited. Re-check before actually submitting.
    halt = read_halt(halt_path)
    if halt is not None:
        order_journal.record_submission(ticker, decision, side=side, outcome="halted", now=now)
        raise HaltedError(
            f"kill switch engaged while awaiting confirmation: {halt.describe()}. "
            f"Nothing was submitted."
        )

    try:
        response = broker.submit_market_order(ticker, side, decision.order.quantity, account_number)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        reason = (
            f"submit_market_order({ticker!r}, {side!r}, {decision.order.quantity}) raised {detail}. "
            f"The order may have been accepted anyway -- reconcile against the broker before clearing."
        )
        halt_write_error = None
        try:
            engage_halt(reason, path=halt_path, now=now)
        except OSError as halt_exc:
            halt_write_error = halt_exc
        try:
            order_journal.record_submission(
                ticker, decision, side=side, outcome="unknown", error=detail, now=now
            )
        except OSError:
            pass  # the halt and the raised error are the signal that matters
        message = f"{reason} Kill switch engaged; account state was NOT updated."
        if halt_write_error is not None:
            message = (
                f"{reason} WARNING: the kill switch could not be written "
                f"({halt_write_error}) -- halt the system by hand immediately."
            )
        raise BrokerCallError(message) from exc

    order_journal.record_submission(
        ticker, decision, side=side, outcome="filed", response=response, now=now
    )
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
