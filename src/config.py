"""Risk/constraint configuration, overridable via environment variables so
operators can tune limits without editing code."""

from __future__ import annotations

import os
from datetime import timedelta

from order_constraints import ConstraintConfig


def _env_float(name: str, default: float) -> float:
    val = os.environ.get(name)
    return float(val) if val is not None else default


def _env_int(name: str, default: int) -> int:
    val = os.environ.get(name)
    return int(val) if val is not None else default


def load_constraint_config() -> ConstraintConfig:
    return ConstraintConfig(
        lockout_period=timedelta(hours=_env_float("MRS_LOCKOUT_HOURS", 24)),
        min_hold=timedelta(hours=_env_float("MRS_MIN_HOLD_HOURS", 4)),
        max_quote_staleness=timedelta(seconds=_env_float("MRS_MAX_QUOTE_STALENESS_SEC", 60)),
        max_price_drift_pct=_env_float("MRS_MAX_PRICE_DRIFT_PCT", 0.01),
        rate_limit_window=timedelta(minutes=_env_float("MRS_RATE_LIMIT_WINDOW_MIN", 5)),
        rate_limit_max_orders=_env_int("MRS_RATE_LIMIT_MAX_ORDERS", 3),
    )


def load_risk_limits() -> dict:
    return {
        "daily_notional_limit": _env_float("MRS_DAILY_NOTIONAL_LIMIT", 5_000.0),
        "max_order_notional": _env_float("MRS_MAX_ORDER_NOTIONAL", 2_000.0),
        "turnover_budget_remaining": _env_float("MRS_TURNOVER_BUDGET", 5_000.0),
        "strategy_capital": _env_float("MRS_STRATEGY_CAPITAL", 10_000.0),
        "stop_loss_pct": _env_float("MRS_STOP_LOSS_PCT", 0.08),
        "min_trade_notional": _env_float("MRS_MIN_TRADE_NOTIONAL", 10.0),
    }
