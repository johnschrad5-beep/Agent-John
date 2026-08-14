from datetime import datetime, timedelta, timezone

from lib import guardrails

GUARDRAILS_CFG = {
    "expected_config_hash": "abc123",
    "hard_failures": {
        "max_signal_age_hours": 20,
        "max_future_skew_minutes": 5,
        "max_abs_weight": 1.0,
        "max_price_drift_pct": 0.02,
        "min_equity": 1000.0,
        "max_orders_per_day": 3,
        "min_weight_change": 0.005,
        "min_order_notional": 50.0,
    },
    "size_caps": {
        "max_daily_weight_change": 0.2,
        "max_order_notional": 5000.0,
        "daily_turnover_budget": 10000.0,
    },
}

NOW = datetime(2024, 6, 3, 20, 0, tzinfo=timezone.utc)


def _signal(**overrides):
    signal = {
        "signal_id": "sig-1",
        "timestamp": NOW.isoformat(),
        "target_weight": 0.5,
        "probability": 0.7,
        "close_price": 100.0,
    }
    signal.update(overrides)
    return signal


def _context(**overrides):
    ctx = {
        "now": NOW,
        "halted": False,
        "current_price": None,
        "equity": 100000.0,
        "current_weight": 0.0,
        "orders_today": [],
    }
    ctx.update(overrides)
    return ctx


def test_approves_a_clean_signal():
    decision = guardrails.evaluate(
        _signal(target_weight=0.03), _context(), GUARDRAILS_CFG, "abc123"
    )
    assert decision.approved
    assert decision.weight_change_approved == 0.03


def test_kill_switch_blocks_everything_else():
    decision = guardrails.evaluate(
        _signal(target_weight=float("nan")), _context(halted=True), GUARDRAILS_CFG, "abc123"
    )
    assert not decision.approved
    assert decision.failures == ["kill_switch_engaged"]


def test_config_hash_mismatch_blocks():
    decision = guardrails.evaluate(_signal(), _context(), GUARDRAILS_CFG, "different-hash")
    assert not decision.approved
    assert any("config_hash_mismatch" in f for f in decision.failures)


def test_stale_signal_blocks():
    old_signal = _signal(timestamp=(NOW - timedelta(hours=25)).isoformat())
    decision = guardrails.evaluate(old_signal, _context(), GUARDRAILS_CFG, "abc123")
    assert not decision.approved
    assert any("stale_signal" in f for f in decision.failures)


def test_future_dated_signal_blocks():
    future_signal = _signal(timestamp=(NOW + timedelta(minutes=30)).isoformat())
    decision = guardrails.evaluate(future_signal, _context(), GUARDRAILS_CFG, "abc123")
    assert not decision.approved
    assert any("future_dated_signal" in f for f in decision.failures)


def test_invalid_weight_blocks():
    decision = guardrails.evaluate(_signal(target_weight=1.5), _context(), GUARDRAILS_CFG, "abc123")
    assert not decision.approved
    assert any("invalid_weight" in f for f in decision.failures)


def test_invalid_probability_blocks():
    decision = guardrails.evaluate(_signal(probability=1.5), _context(), GUARDRAILS_CFG, "abc123")
    assert not decision.approved
    assert any("invalid_probability" in f for f in decision.failures)


def test_price_drift_blocks():
    decision = guardrails.evaluate(
        _signal(close_price=100.0), _context(current_price=105.0), GUARDRAILS_CFG, "abc123"
    )
    assert not decision.approved
    assert any("price_drift" in f for f in decision.failures)


def test_equity_floor_blocks():
    decision = guardrails.evaluate(_signal(), _context(equity=500.0), GUARDRAILS_CFG, "abc123")
    assert not decision.approved
    assert any("equity_floor" in f for f in decision.failures)


def test_order_rate_limit_blocks():
    orders = [{"notional_approved": 0.0}] * 3
    decision = guardrails.evaluate(_signal(), _context(orders_today=orders), GUARDRAILS_CFG, "abc123")
    assert not decision.approved
    assert any("order_rate_limit" in f for f in decision.failures)


def test_dust_sized_change_blocks():
    decision = guardrails.evaluate(
        _signal(target_weight=0.001), _context(current_weight=0.0), GUARDRAILS_CFG, "abc123"
    )
    assert not decision.approved
    assert any("dust_sized_change" in f for f in decision.failures)


def test_daily_weight_change_cap_clamps():
    cfg = dict(GUARDRAILS_CFG)
    cfg["size_caps"] = dict(
        GUARDRAILS_CFG["size_caps"], max_order_notional=1e9, daily_turnover_budget=1e9
    )
    decision = guardrails.evaluate(
        _signal(target_weight=1.0), _context(current_weight=0.0), cfg, "abc123"
    )
    assert decision.approved
    assert decision.weight_change_approved == 0.2
    assert "max_daily_weight_change" in decision.caps_applied


def test_order_notional_cap_clamps():
    cfg = dict(GUARDRAILS_CFG)
    cfg["size_caps"] = dict(GUARDRAILS_CFG["size_caps"], max_order_notional=1000.0)
    decision = guardrails.evaluate(
        _signal(target_weight=0.1), _context(current_weight=0.0, equity=100000.0), cfg, "abc123"
    )
    assert decision.approved
    assert decision.notional_approved == 1000.0
    assert "max_order_notional" in decision.caps_applied


def test_turnover_budget_caps_remaining_room():
    cfg = dict(GUARDRAILS_CFG)
    cfg["size_caps"] = dict(GUARDRAILS_CFG["size_caps"], daily_turnover_budget=1000.0)
    orders = [{"notional_approved": 900.0}]
    decision = guardrails.evaluate(
        _signal(target_weight=0.1),
        _context(current_weight=0.0, equity=100000.0, orders_today=orders),
        cfg,
        "abc123",
    )
    assert decision.approved
    assert decision.notional_approved == 100.0
    assert "daily_turnover_budget" in decision.caps_applied


def test_turnover_budget_exhausted_zeroes_order():
    cfg = dict(GUARDRAILS_CFG)
    cfg["size_caps"] = dict(GUARDRAILS_CFG["size_caps"], daily_turnover_budget=500.0)
    orders = [{"notional_approved": 500.0}]
    decision = guardrails.evaluate(
        _signal(target_weight=0.1),
        _context(current_weight=0.0, equity=100000.0, orders_today=orders),
        cfg,
        "abc123",
    )
    assert decision.approved
    assert decision.weight_change_approved == 0.0
    assert decision.notional_approved == 0.0
