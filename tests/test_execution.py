from datetime import datetime, timedelta, timezone

import pytest

from src.config import load_constraint_config, load_risk_limits
from src.execution import (
    BrokerCallError,
    ExecutionError,
    HaltedError,
    build_candidate_order,
    execute,
)
from src.killswitch import engage_halt, read_halt
from src.state_store import OrderJournal, SignalJournal, StateStore
from tests.fakes import ExplodingBroker, FakeBroker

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


# --- Kill switch: checked first, before any broker call ----------------------


@pytest.fixture
def rt(tmp_path):
    """The runtime files tests/conftest.py already pointed src.execution at."""
    return tmp_path / "HALT", OrderJournal(tmp_path / "orders.jsonl")


def test_halt_blocks_before_any_broker_call(env, rt):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    engage_halt("stood down for maintenance", path=halt_path)
    broker = FakeBroker(account_number=ACCOUNT)

    with pytest.raises(HaltedError, match="stood down for maintenance"):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path,
        )

    assert broker.calls == []          # not one broker call was made
    assert broker.submitted_orders == []
    assert orders.read_all() == []     # no decision was even reached


def test_halt_blocks_a_stop_loss_too(env, rt):
    """A stop-loss bypasses every rule except the kill switch."""
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(1.0), now=NOW)
    store.record_order_filled("SPY", notional=1000.0, is_new_position=True, price=100.0, now=NOW - timedelta(hours=1))
    engage_halt("halted", path=halt_path)
    broker = FakeBroker(account_number=ACCOUNT, price=90.0, quantity=10.0)  # 10% drawdown

    with pytest.raises(HaltedError):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path,
        )
    assert broker.calls == []


def test_halt_engaged_while_awaiting_confirmation_blocks_submission(env, rt):
    """The confirm prompt can sit for a long time; a halt during it must win."""
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    broker = FakeBroker(account_number=ACCOUNT)

    def confirm_then_halt(_prompt):
        engage_halt("halted while the operator was deciding", path=halt_path)
        return "y"

    with pytest.raises(HaltedError, match="while awaiting confirmation"):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=confirm_then_halt, now=NOW,
            order_journal=orders, halt_path=halt_path,
        )
    assert broker.submitted_orders == []
    assert [r["outcome"] for r in orders.read_all() if r["event"] == "submission"] == ["halted"]


# --- Config pin: changes are inert until pinned ------------------------------


def test_unpinned_config_change_blocks_every_order(env, rt, monkeypatch):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    monkeypatch.setenv("MRS_MAX_ORDER_NOTIONAL", "999999")  # pin now disagrees
    broker = FakeBroker(account_number=ACCOUNT)

    with pytest.raises(ExecutionError, match="config hash mismatch"):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path,
        )
    assert broker.calls == []


def test_missing_pin_blocks_every_order(env, rt, tmp_path):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    broker = FakeBroker(account_number=ACCOUNT)

    with pytest.raises(ExecutionError, match="no usable expected_config_hash"):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path, pin_path=tmp_path / "absent.json",
        )
    assert broker.calls == []


# --- Broker exceptions halt, they don't retry -------------------------------


def test_submit_exception_halts_and_leaves_state_untouched(env, rt):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    broker = ExplodingBroker(account_number=ACCOUNT, fail_on="submit_market_order")

    with pytest.raises(BrokerCallError, match="may have been accepted anyway"):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path,
        )

    halt = read_halt(halt_path)
    assert halt is not None and "submit_market_order" in halt.reason
    # The order may or may not have landed, so state must NOT claim it did.
    assert store.get_position_meta("SPY") is None
    submissions = [r for r in orders.read_all() if r["event"] == "submission"]
    assert [r["outcome"] for r in submissions] == ["unknown"]
    assert "RuntimeError" in submissions[0]["error"]


def test_submit_exception_is_not_retried(env, rt):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    broker = ExplodingBroker(account_number=ACCOUNT, fail_on="submit_market_order")

    with pytest.raises(BrokerCallError):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path,
        )
    assert broker.calls.count("submit_market_order") == 1


@pytest.mark.parametrize("failing_call", ["get_account_number", "get_quote", "get_position_quantity"])
def test_read_only_broker_exceptions_also_halt(env, rt, failing_call):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    broker = ExplodingBroker(account_number=ACCOUNT, fail_on=failing_call)

    with pytest.raises(BrokerCallError, match=failing_call):
        execute(
            "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path,
        )
    assert read_halt(halt_path) is not None
    assert broker.submitted_orders == []


def test_a_halt_from_one_run_blocks_the_next(env, rt):
    """The halt a failed run writes is what stops the next scheduled run."""
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)

    first = ExplodingBroker(account_number=ACCOUNT, fail_on="get_quote")
    with pytest.raises(BrokerCallError):
        execute(
            "SPY", first, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path,
        )

    second = FakeBroker(account_number=ACCOUNT)  # a healthy broker, next run
    with pytest.raises(HaltedError):
        execute(
            "SPY", second, store, journal, load_constraint_config(), load_risk_limits(),
            mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
            order_journal=orders, halt_path=halt_path,
        )
    assert second.calls == []


# --- Order journal ----------------------------------------------------------


def test_every_decision_is_journaled_even_when_rejected(env, rt):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.9), now=NOW)
    store.record_stop_out("SPY", now=NOW - timedelta(minutes=1))  # triggers lockout
    broker = FakeBroker(account_number=ACCOUNT)

    execute(
        "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
        mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
        order_journal=orders, halt_path=halt_path,
    )
    (record,) = orders.read_all()
    assert record["event"] == "decision"
    assert record["verdict"] == "rejected"
    assert record["rule"] == "reentry_lockout"
    assert record["config_hash"] and record["git_revision"]


def test_dry_run_journals_a_decision_but_no_submission(env, rt):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    broker = FakeBroker(account_number=ACCOUNT)

    execute(
        "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
        mode="dry-run", expected_account_number=ACCOUNT, now=NOW,
        order_journal=orders, halt_path=halt_path,
    )
    events = [r["event"] for r in orders.read_all()]
    assert events == ["decision"]
    assert orders.read_all()[0]["mode"] == "dry-run"


def test_successful_submission_journals_the_broker_response(env, rt):
    store, journal = env
    halt_path, orders = rt
    journal.append(make_signal(0.5), now=NOW)
    broker = FakeBroker(account_number=ACCOUNT)

    execute(
        "SPY", broker, store, journal, load_constraint_config(), load_risk_limits(),
        mode="live", expected_account_number=ACCOUNT, confirm=lambda _: "y", now=NOW,
        order_journal=orders, halt_path=halt_path,
    )
    decision, submission = orders.read_all()
    assert decision["event"] == "decision"
    assert submission["event"] == "submission"
    assert submission["outcome"] == "filed"
    assert submission["broker_response"]["side"] == "buy"
