"""Risk/constraint configuration, overridable via environment variables so
operators can tune limits without editing code.

The effective configuration is hashable (`content_hash`) and must be pinned in
guardrails.json before any order is allowed through -- see `verify_config_pin`.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import timedelta
from pathlib import Path

from order_constraints import ConstraintConfig

from .paths import PIN_PATH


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


def config_payload() -> dict:
    """The effective risk configuration, in a canonical, hashable form.

    This is what `content_hash` hashes and what `guardrails.json` pins. It
    covers the *resolved* values, so overriding any MRS_* environment variable
    changes the hash and blocks orders until the pin is deliberately updated.
    """
    constraints = load_constraint_config()
    return {
        "constraints": {
            "lockout_period_sec": constraints.lockout_period.total_seconds(),
            "min_hold_sec": constraints.min_hold.total_seconds(),
            "max_quote_staleness_sec": constraints.max_quote_staleness.total_seconds(),
            "max_price_drift_pct": constraints.max_price_drift_pct,
            "rate_limit_window_sec": constraints.rate_limit_window.total_seconds(),
            "rate_limit_max_orders": constraints.rate_limit_max_orders,
        },
        "risk_limits": load_risk_limits(),
    }


def content_hash() -> str:
    """sha256 of the effective risk configuration."""
    canonical = json.dumps(config_payload(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class ConfigPinError(Exception):
    """Raised when guardrails.json does not pin the current configuration."""


def read_pin(path: Path = PIN_PATH) -> str | None:
    """The hash pinned in guardrails.json, or None if there is no usable pin."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    pinned = data.get("expected_config_hash")
    return pinned if isinstance(pinned, str) and pinned else None


def verify_config_pin(path: Path = PIN_PATH) -> str:
    """Returns the current config hash, or raises ConfigPinError.

    A config change is inert until pinned: if guardrails.json is missing, or
    pins a different hash than the config currently resolves to, every order
    is blocked. Updating the pin is a separate, conscious step
    (`scripts/pin_config.py --write`) -- nothing in the signal or execute path
    may do it automatically.
    """
    current = content_hash()
    pinned = read_pin(path)
    if pinned is None:
        raise ConfigPinError(
            f"no usable expected_config_hash in {path}; current config hashes to "
            f"{current}. Review the config, then run: python3 scripts/pin_config.py --write"
        )
    if pinned != current:
        raise ConfigPinError(
            f"config hash mismatch: {path} pins {pinned} but the current "
            f"configuration hashes to {current}. Either revert the config change or, "
            f"if it was intended, run: python3 scripts/pin_config.py --write"
        )
    return current
