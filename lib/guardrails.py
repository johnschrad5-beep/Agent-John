"""The only judgment-free part of the pipeline: pure arithmetic checks against a
signal record plus current execution context. Hard failures reject the order
outright; size caps clamp it. See RUNBOOK.md for what each check means.
"""
import math
from datetime import datetime, timezone


class Decision:
    def __init__(self):
        self.failures = []
        self.warnings = []
        self.caps_applied = []
        self.weight_change_requested = 0.0
        self.weight_change_approved = 0.0
        self.notional_approved = 0.0

    @property
    def approved(self):
        return len(self.failures) == 0


def _parse_ts(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def evaluate(signal, context, guardrails_cfg, config_hash):
    """
    signal: the journaled signal record (dict) from logs/signals.jsonl
    context: dict with keys: now (tz-aware datetime), halted (bool),
             current_price (float or None), equity (float),
             current_weight (float), orders_today (list of order records)
    """
    decision = Decision()
    hard = guardrails_cfg["hard_failures"]

    if context["halted"]:
        decision.failures.append("kill_switch_engaged")
        return decision

    expected_hash = guardrails_cfg.get("expected_config_hash")
    if expected_hash and expected_hash != config_hash:
        decision.failures.append(
            f"config_hash_mismatch: expected {expected_hash}, got {config_hash}"
        )

    now = context["now"]
    signal_ts = _parse_ts(signal["timestamp"])
    age_hours = (now - signal_ts).total_seconds() / 3600.0
    if age_hours > hard["max_signal_age_hours"]:
        decision.failures.append(f"stale_signal: {age_hours:.1f}h old")
    if age_hours < -(hard["max_future_skew_minutes"] / 60.0):
        decision.failures.append(f"future_dated_signal: {-age_hours * 60:.1f}m ahead")

    target_weight = signal["target_weight"]
    if not math.isfinite(target_weight) or abs(target_weight) > hard["max_abs_weight"]:
        decision.failures.append(f"invalid_weight: {target_weight}")

    probability = signal["probability"]
    if not math.isfinite(probability) or not (0.0 <= probability <= 1.0):
        decision.failures.append(f"invalid_probability: {probability}")

    current_price = context.get("current_price")
    if current_price is not None:
        signal_price = signal["close_price"]
        drift = abs(current_price - signal_price) / signal_price
        if drift > hard["max_price_drift_pct"]:
            decision.failures.append(f"price_drift: {drift:.4%}")

    equity = context["equity"]
    if equity < hard["min_equity"]:
        decision.failures.append(f"equity_floor: equity {equity} < {hard['min_equity']}")

    orders_today = context.get("orders_today", [])
    if len(orders_today) >= hard["max_orders_per_day"]:
        decision.failures.append(
            f"order_rate_limit: {len(orders_today)} orders already today"
        )

    weight_change = target_weight - context["current_weight"]
    decision.weight_change_requested = weight_change

    if abs(weight_change) < hard["min_weight_change"]:
        decision.failures.append(f"dust_sized_change: {weight_change:.4f}")

    notional = abs(weight_change) * equity
    if notional > 0 and notional < hard["min_order_notional"]:
        decision.failures.append(f"dust_sized_change: notional {notional:.2f}")

    if decision.failures:
        return decision

    caps = guardrails_cfg["size_caps"]
    approved_change = weight_change
    max_daily = caps["max_daily_weight_change"]
    if abs(approved_change) > max_daily:
        approved_change = math.copysign(max_daily, approved_change)
        decision.caps_applied.append("max_daily_weight_change")

    approved_notional = abs(approved_change) * equity
    max_order_notional = caps["max_order_notional"]
    if approved_notional > max_order_notional:
        approved_change = math.copysign(max_order_notional / equity, approved_change)
        approved_notional = max_order_notional
        decision.caps_applied.append("max_order_notional")

    turnover_used = sum(o.get("notional_approved", 0.0) for o in orders_today)
    remaining_budget = max(0.0, caps["daily_turnover_budget"] - turnover_used)
    if approved_notional > remaining_budget:
        if remaining_budget <= 0:
            approved_change = 0.0
        else:
            approved_change = math.copysign(remaining_budget / equity, approved_change)
        approved_notional = abs(approved_change) * equity
        decision.caps_applied.append("daily_turnover_budget")

    decision.weight_change_approved = approved_change
    decision.notional_approved = approved_notional
    return decision
