"""Shared data types for the order constraint pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import Enum


class Action(Enum):
    """What the proposed order does to the existing position."""

    OPEN = "open"  # new entry, no existing position
    ADD = "add"  # increases an existing position
    REDUCE = "reduce"  # partial close
    CLOSE = "close"  # full close
    STOP = "stop"  # stop-loss triggered close


class Verdict(Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    CLAMPED = "clamped"


@dataclass(frozen=True)
class OrderRequest:
    """A candidate order coming out of the model target (rule 6)."""

    symbol: str
    action: Action
    quantity: float
    price: float
    notional: float
    is_stop_loss: bool = False

    def with_quantity(self, quantity: float, notional: float) -> "OrderRequest":
        return replace(self, quantity=quantity, notional=notional)


@dataclass(frozen=True)
class PositionState:
    symbol: str
    quantity: float = 0.0
    opened_at: datetime | None = None


@dataclass(frozen=True)
class MarketState:
    quote_price: float
    quote_time: datetime
    now: datetime


@dataclass(frozen=True)
class AccountState:
    position: PositionState | None = None
    last_stop_out_at: dict[str, datetime] = field(default_factory=dict)
    recent_order_times: tuple[datetime, ...] = field(default_factory=tuple)
    daily_notional_traded: float = 0.0
    daily_notional_limit: float = float("inf")
    max_order_notional: float = float("inf")
    turnover_budget_remaining: float = float("inf")


@dataclass(frozen=True)
class ConstraintConfig:
    lockout_period: timedelta
    min_hold: timedelta
    max_quote_staleness: timedelta
    max_price_drift_pct: float
    rate_limit_window: timedelta
    rate_limit_max_orders: int


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    rule: str
    reason: str
    order: OrderRequest
