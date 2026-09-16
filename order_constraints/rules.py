"""Individual constraint checks, evaluated in priority order by pipeline.py.

Each check function returns a Decision when it wants to short-circuit the
pipeline (reject or clamp), or None when the order should fall through to
the next stage.
"""

from __future__ import annotations

from .types import (
    Action,
    AccountState,
    ConstraintConfig,
    Decision,
    MarketState,
    OrderRequest,
    Verdict,
)


def check_halt(order: OrderRequest, halt_reason: str | None) -> Decision | None:
    """Rule 0: the kill switch overrides every rule below, stop-loss included.

    `halt_reason` is supplied by the caller (see src.killswitch.read_halt) so
    this package stays stateless and does no I/O of its own.
    """
    if halt_reason is None:
        return None
    return Decision(
        verdict=Verdict.REJECTED,
        rule="halt",
        reason=f"kill switch engaged: {halt_reason}",
        order=order,
    )


def check_stop_loss(order: OrderRequest) -> Decision | None:
    """Rule 1: stop-loss overrides everything below, including hold and size cap."""
    if order.is_stop_loss or order.action is Action.STOP:
        return Decision(
            verdict=Verdict.APPROVED,
            rule="stop_loss",
            reason="stop-loss order overrides all downstream constraints",
            order=order,
        )
    return None


def check_reentry_lockout(
    order: OrderRequest,
    account: AccountState,
    config: ConstraintConfig,
    now,
) -> Decision | None:
    """Rule 2: blocks new entries for lockout_period after a stop-out on that symbol."""
    if order.action is not Action.OPEN:
        return None
    last_stop = account.last_stop_out_at.get(order.symbol)
    if last_stop is None:
        return None
    unlocks_at = last_stop + config.lockout_period
    if now < unlocks_at:
        return Decision(
            verdict=Verdict.REJECTED,
            rule="reentry_lockout",
            reason=f"{order.symbol} locked out until {unlocks_at.isoformat()} after prior stop-out",
            order=order,
        )
    return None


def check_minimum_hold(
    order: OrderRequest,
    account: AccountState,
    config: ConstraintConfig,
    now,
) -> Decision | None:
    """Rule 3: blocks reductions/closes before min_hold elapses. Adds and stops pass through."""
    if order.action not in (Action.REDUCE, Action.CLOSE):
        return None
    position = account.position
    if position is None or position.opened_at is None:
        return None
    held_for = now - position.opened_at
    if held_for < config.min_hold:
        return Decision(
            verdict=Verdict.REJECTED,
            rule="minimum_hold",
            reason=(
                f"{order.symbol} held for {held_for}, below minimum hold "
                f"{config.min_hold}"
            ),
            order=order,
        )
    return None


def check_guardrails(
    order: OrderRequest,
    market: MarketState,
    account: AccountState,
    config: ConstraintConfig,
) -> Decision | None:
    """Rule 4: staleness, price drift, and order-rate limits."""
    staleness = market.now - market.quote_time
    if staleness > config.max_quote_staleness:
        return Decision(
            verdict=Verdict.REJECTED,
            rule="guardrail_staleness",
            reason=f"quote is {staleness} old, exceeds {config.max_quote_staleness}",
            order=order,
        )

    if market.quote_price > 0:
        drift_pct = abs(order.price - market.quote_price) / market.quote_price
        if drift_pct > config.max_price_drift_pct:
            return Decision(
                verdict=Verdict.REJECTED,
                rule="guardrail_price_drift",
                reason=(
                    f"order price {order.price} drifted {drift_pct:.2%} from "
                    f"quote {market.quote_price}, exceeds {config.max_price_drift_pct:.2%}"
                ),
                order=order,
            )

    window_start = market.now - config.rate_limit_window
    recent_orders = [t for t in account.recent_order_times if t >= window_start]
    if len(recent_orders) >= config.rate_limit_max_orders:
        return Decision(
            verdict=Verdict.REJECTED,
            rule="guardrail_rate_limit",
            reason=(
                f"{len(recent_orders)} orders in the last {config.rate_limit_window}, "
                f"at limit of {config.rate_limit_max_orders}"
            ),
            order=order,
        )
    return None


def apply_size_clamping(order: OrderRequest, account: AccountState) -> Decision | None:
    """Rule 5: clamps quantity/notional to daily change, notional, and turnover budgets."""
    remaining_daily = account.daily_notional_limit - account.daily_notional_traded
    max_notional = min(
        account.max_order_notional,
        remaining_daily,
        account.turnover_budget_remaining,
    )

    if max_notional <= 0:
        return Decision(
            verdict=Verdict.REJECTED,
            rule="size_clamp",
            reason="no remaining notional budget (daily limit, per-order cap, or turnover budget exhausted)",
            order=order,
        )

    if order.notional <= max_notional:
        return None

    clamp_ratio = max_notional / order.notional
    clamped_order = order.with_quantity(
        quantity=order.quantity * clamp_ratio,
        notional=max_notional,
    )
    return Decision(
        verdict=Verdict.CLAMPED,
        rule="size_clamp",
        reason=(
            f"requested notional {order.notional} exceeds available budget "
            f"{max_notional}, clamped by {clamp_ratio:.2%}"
        ),
        order=clamped_order,
    )
