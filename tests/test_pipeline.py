from datetime import datetime, timedelta

import pytest

from order_constraints import (
    Action,
    AccountState,
    ConstraintConfig,
    MarketState,
    OrderRequest,
    PositionState,
    Verdict,
    evaluate_order,
)

NOW = datetime(2026, 1, 1, 12, 0, 0)


def make_config(**overrides) -> ConstraintConfig:
    defaults = dict(
        lockout_period=timedelta(hours=1),
        min_hold=timedelta(minutes=30),
        max_quote_staleness=timedelta(seconds=10),
        max_price_drift_pct=0.01,
        rate_limit_window=timedelta(minutes=1),
        rate_limit_max_orders=5,
    )
    defaults.update(overrides)
    return ConstraintConfig(**defaults)


def make_market(**overrides) -> MarketState:
    defaults = dict(quote_price=100.0, quote_time=NOW, now=NOW)
    defaults.update(overrides)
    return MarketState(**defaults)


def make_account(**overrides) -> AccountState:
    return AccountState(**overrides)


def make_order(**overrides) -> OrderRequest:
    defaults = dict(
        symbol="AAPL",
        action=Action.OPEN,
        quantity=10.0,
        price=100.0,
        notional=1000.0,
    )
    defaults.update(overrides)
    return OrderRequest(**defaults)


# --- Rule 0: the kill switch overrides everything ----------------------------


def test_halt_rejects_an_otherwise_clean_order():
    decision = evaluate_order(make_order(), make_account(), make_market(), make_config(), halt_reason="maintenance")
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "halt"
    assert "maintenance" in decision.reason


def test_halt_overrides_even_a_stop_loss():
    """HALT is the one thing a stop-loss does not bypass."""
    order = make_order(action=Action.STOP, is_stop_loss=True)
    decision = evaluate_order(order, make_account(), make_market(), make_config(), halt_reason="stood down")
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "halt"


def test_halt_leaves_the_order_unmodified():
    order = make_order()
    decision = evaluate_order(order, make_account(), make_market(), make_config(), halt_reason="x")
    assert decision.order == order


def test_no_halt_reason_falls_through():
    decision = evaluate_order(make_order(), make_account(), make_market(), make_config(), halt_reason=None)
    assert decision.rule != "halt"


def test_halt_defaults_to_absent_for_existing_callers():
    """evaluate_order's halt argument is optional, so rule 0 is opt-in for
    library callers; src.execution.execute checks the real file itself."""
    decision = evaluate_order(make_order(), make_account(), make_market(), make_config())
    assert decision.rule != "halt"


# --- Rule 1: stop-loss overrides everything ---------------------------------


def test_stop_loss_bypasses_lockout():
    order = make_order(action=Action.STOP, symbol="AAPL")
    account = make_account(last_stop_out_at={"AAPL": NOW - timedelta(minutes=1)})
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.APPROVED
    assert decision.rule == "stop_loss"


def test_stop_loss_bypasses_minimum_hold():
    order = make_order(action=Action.STOP, symbol="AAPL", quantity=5, notional=500)
    position = PositionState(symbol="AAPL", quantity=5, opened_at=NOW - timedelta(minutes=1))
    account = make_account(position=position)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.APPROVED
    assert decision.rule == "stop_loss"


def test_stop_loss_bypasses_size_clamp():
    order = make_order(action=Action.STOP, quantity=1000, notional=100_000)
    account = make_account(max_order_notional=100)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.APPROVED
    assert decision.order.notional == 100_000  # unclamped


def test_is_stop_loss_flag_also_triggers_override():
    order = make_order(action=Action.CLOSE, is_stop_loss=True)
    position = PositionState(symbol="AAPL", opened_at=NOW - timedelta(minutes=1))
    account = make_account(position=position)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.APPROVED
    assert decision.rule == "stop_loss"


# --- Rule 2: re-entry lockout -------------------------------------------------


def test_reentry_lockout_blocks_new_entry_after_stop_out():
    order = make_order(action=Action.OPEN, symbol="AAPL")
    account = make_account(last_stop_out_at={"AAPL": NOW - timedelta(minutes=1)})
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "reentry_lockout"


def test_reentry_lockout_expires_after_lockout_period():
    order = make_order(action=Action.OPEN, symbol="AAPL")
    account = make_account(last_stop_out_at={"AAPL": NOW - timedelta(hours=2)})
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is not Verdict.REJECTED or decision.rule != "reentry_lockout"


def test_reentry_lockout_does_not_block_adds():
    order = make_order(action=Action.ADD, symbol="AAPL")
    position = PositionState(symbol="AAPL", quantity=1, opened_at=NOW - timedelta(hours=5))
    account = make_account(
        position=position,
        last_stop_out_at={"AAPL": NOW - timedelta(minutes=1)},
    )
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.rule != "reentry_lockout"


def test_reentry_lockout_only_applies_to_same_symbol():
    order = make_order(action=Action.OPEN, symbol="MSFT")
    account = make_account(last_stop_out_at={"AAPL": NOW - timedelta(minutes=1)})
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.rule != "reentry_lockout"


# --- Rule 3: minimum hold -----------------------------------------------------


def test_minimum_hold_blocks_early_reduction():
    order = make_order(action=Action.REDUCE, symbol="AAPL")
    position = PositionState(symbol="AAPL", quantity=10, opened_at=NOW - timedelta(minutes=5))
    account = make_account(position=position)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "minimum_hold"


def test_minimum_hold_blocks_early_close():
    order = make_order(action=Action.CLOSE, symbol="AAPL")
    position = PositionState(symbol="AAPL", quantity=10, opened_at=NOW - timedelta(minutes=5))
    account = make_account(position=position)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "minimum_hold"


def test_minimum_hold_allows_reduction_once_elapsed():
    order = make_order(action=Action.REDUCE, symbol="AAPL")
    position = PositionState(symbol="AAPL", quantity=10, opened_at=NOW - timedelta(hours=1))
    account = make_account(position=position)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.rule != "minimum_hold"


def test_minimum_hold_does_not_block_adds():
    order = make_order(action=Action.ADD, symbol="AAPL")
    position = PositionState(symbol="AAPL", quantity=10, opened_at=NOW - timedelta(minutes=1))
    account = make_account(position=position)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.rule != "minimum_hold"


# --- Rule 4: guardrails -------------------------------------------------------


def test_guardrail_rejects_stale_quote():
    order = make_order(action=Action.OPEN)
    market = make_market(quote_time=NOW - timedelta(seconds=60), now=NOW)
    decision = evaluate_order(order, make_account(), market, make_config())
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "guardrail_staleness"


def test_guardrail_rejects_price_drift():
    order = make_order(action=Action.OPEN, price=110.0)
    market = make_market(quote_price=100.0)
    decision = evaluate_order(order, make_account(), market, make_config())
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "guardrail_price_drift"


def test_guardrail_rejects_rate_limit_exceeded():
    order = make_order(action=Action.OPEN)
    recent = tuple(NOW - timedelta(seconds=i) for i in range(5))
    account = make_account(recent_order_times=recent)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "guardrail_rate_limit"


def test_guardrail_passes_when_clean():
    order = make_order(action=Action.OPEN)
    decision = evaluate_order(order, make_account(), make_market(), make_config())
    assert decision.verdict is Verdict.APPROVED


# --- Rule 5: size clamping ----------------------------------------------------


def test_size_clamping_reduces_oversized_order():
    order = make_order(quantity=100, notional=10_000)
    account = make_account(max_order_notional=2_000)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.CLAMPED
    assert decision.order.notional == pytest.approx(2_000)
    assert decision.order.quantity == pytest.approx(20)


def test_size_clamping_respects_daily_limit():
    order = make_order(quantity=100, notional=10_000)
    account = make_account(daily_notional_limit=5_000, daily_notional_traded=4_500)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.CLAMPED
    assert decision.order.notional == pytest.approx(500)


def test_size_clamping_respects_turnover_budget():
    order = make_order(quantity=100, notional=10_000)
    account = make_account(turnover_budget_remaining=1_000)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.CLAMPED
    assert decision.order.notional == pytest.approx(1_000)


def test_size_clamping_rejects_when_budget_exhausted():
    order = make_order(quantity=100, notional=10_000)
    account = make_account(daily_notional_limit=1_000, daily_notional_traded=1_000)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.REJECTED
    assert decision.rule == "size_clamp"


def test_size_clamping_does_not_touch_orders_within_budget():
    order = make_order(quantity=10, notional=1_000)
    account = make_account(max_order_notional=5_000)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.verdict is Verdict.APPROVED
    assert decision.order.notional == 1_000


# --- Rule 6: model target ------------------------------------------------------


def test_model_target_approved_unmodified_when_all_checks_pass():
    order = make_order()
    decision = evaluate_order(order, make_account(), make_market(), make_config())
    assert decision.verdict is Verdict.APPROVED
    assert decision.rule == "model_target"
    assert decision.order == order


# --- Priority interaction: lockout should still block after hold satisfied ----


def test_lockout_takes_priority_over_guardrails_for_open():
    order = make_order(action=Action.OPEN, price=110.0)  # would also fail drift
    market = make_market(quote_price=100.0)
    account = make_account(last_stop_out_at={"AAPL": NOW - timedelta(minutes=1)})
    decision = evaluate_order(order, account, market, make_config())
    assert decision.rule == "reentry_lockout"


def test_minimum_hold_takes_priority_over_size_clamping():
    order = make_order(action=Action.REDUCE, quantity=100, notional=10_000)
    position = PositionState(symbol="AAPL", quantity=100, opened_at=NOW - timedelta(minutes=1))
    account = make_account(position=position, max_order_notional=100)
    decision = evaluate_order(order, account, make_market(), make_config())
    assert decision.rule == "minimum_hold"
