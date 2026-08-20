from datetime import datetime, timedelta, timezone

import pytest

from src.config import load_constraint_config, load_risk_limits
from src.execution import ExecutionError, build_candidate_order, execute
from src.state_store import SignalJournal, StateStore
from tests.fakes import FakeBroker

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
ACCOUNT = "429478563"


def make_signal(exposure):
    return {"ticker": "SPY", "target_exposure": exposure}


def test_build_candidate_order_opens_new_position():
    order, side = build_candidate_order("SPY", price=100.0, quantity=0, position_meta=None, signal=make_signal(0.5), risk_limits=load_risk_limits())
    assert side == "buy"
    assert order.action.value == "open"
    assert order.notional == pytest.approx(0.5 * load_risk_limits()["strategy_capital"])


def test_build_candidate_order_no_trade_when_at_target():
    limits = load_risk_limits()
    quantity = (0.5 * limits["strategy_capital"]) / 100.0
    order, side = build_candidate_order("SPY", price=100.0, quantity=quantity, position_meta=None, signal=make_signal(0.5), risk_limits=limits)
    assert order is None and side is None


def test_build_candidate_order_reduces_when_target_drops():
    limits = load_risk_limits()
    quantity = (1.0 * limits["strategy_capital"]) / 100.0
    order, side = build_candidate_order("SPY", price=100.0, quantity=quantity, position_meta=None, signal=make_signal(0.2), risk_limits=limits)
    assert side == "sell"
    assert order.action.value == "reduce"


def test_build_candidate_order_stop_loss_overrides_target():
    limits = load_risk_limits()
    position_meta = {"entry_price": 100.0}
    # price down 10%, stop_loss_pct default 8% -> should trigger stop
    order, side = build_candidate_order("SPY", price=90.0, quantity=10, position_meta=position_meta, signal=make_signal(1.0), risk_limits=limits)
    assert side == "sell"
    assert order.action.value == "stop"
    assert order.is_stop_loss is True
    assert order.quantity == 10  # full close


def test_build_candidate_order_no_stop_when_within_threshold():
    limits = load_risk_limits()
    position_meta = {"entry_price": 100.0}
    order, side = build_candidate_order("SPY", price=97.0, quantity=10, position_meta=position_meta, signal=make_signal(1.0), risk_limits=limits)
    assert order is None or order.action.value != "stop"


@pytest.fixture
def env(tmp_path):
    store = StateStore(tmp_path / "state.json")
    journal = SignalJournal(tmp_path / "signals.jsonl")
    return store, journal


def test_execute_raises_on_account_mismatch(env):
    store, journal = env
    broker = FakeBroker(account_number="000000000")
    with pytest.raises(ExecutionError):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="dry-run", expected_account_number=ACCOUNT, now=NOW,
        )


def test_execute_raises_when_no_signal_journaled(env):
    store, journal = env
    broker = FakeBroker(account_number=ACCOUNT)
    with pytest.raises(ExecutionError):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="dry-run", expected_account_number=ACCOUNT, now=NOW,
        )


def test_execute_dry_run_never_submits(env):
    store, journal = env
    journal.append(make_signal(0.5), now=NOW)
    broker = FakeBroker(account_number=ACCOUNT, price=100.0, quantity=0.0)

    decision = execute(
        "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
        mode="dry-run", expected_account_number=ACCOUNT, now=NOW,
    )
    assert decision.verdict.value in ("approved", "clamped")
    assert broker.submitted_orders == []


def test_execute_live_submits_when_confirmed(env):
    store, journal = env
    journal.append(make_signal(0.5), now=NOW)
    broker = FakeBroker(account_number=ACCOUNT, price=100.0, quantity=0.0)

    decision = execute(
        "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
        mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
    )
    assert len(broker.submitted_orders) == 1
    assert broker.submitted_orders[0]["side"] == "buy"
    assert store.get_position_meta("SPY") is not None


def test_execute_live_cancelled_when_not_confirmed(env):
    store, journal = env
    journal.append(make_signal(0.5), now=NOW)
    broker = FakeBroker(account_number=ACCOUNT, price=100.0, quantity=0.0)

    execute(
        "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
        mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "n", now=NOW,
    )
    assert broker.submitted_orders == []


def test_execute_rejected_order_never_submitted(env):
    store, journal = env
    journal.append(make_signal(0.9), now=NOW)
    # a recent stop-out on SPY should trigger reentry lockout for a fresh OPEN
    store.record_stop_out("SPY", now=NOW - timedelta(minutes=1))
    broker = FakeBroker(account_number=ACCOUNT, price=100.0, quantity=0.0)

    decision = execute(
        "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
        mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
    )
    assert decision.verdict.value == "rejected"
    assert decision.rule == "reentry_lockout"
    assert broker.submitted_orders == []


def test_execute_stop_loss_bypasses_lockout_and_submits(env):
    store, journal = env
    journal.append(make_signal(1.0), now=NOW)
    store.record_order_filled("SPY", notional=1000.0, is_new_position=True, price=100.0, now=NOW - timedelta(hours=1))
    broker = FakeBroker(account_number=ACCOUNT, price=90.0, quantity=10.0)  # 10% drawdown -> stop

    decision = execute(
        "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
        mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
    )
    assert decision.rule == "stop_loss"
    assert len(broker.submitted_orders) == 1
    assert broker.submitted_orders[0]["side"] == "sell"
    assert store.get_position_meta("SPY") is None
