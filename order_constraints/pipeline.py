"""Priority pipeline that gates a proposed order through all seven rules.

Priority order (each stage can short-circuit everything below it):
    0. Halt             kill switch; overrides everything, stop-loss included
    1. Stop-loss        overrides everything below, including hold and size cap
    2. Re-entry lockout blocks new entries after a stop-out
    3. Minimum hold     blocks reductions only; adds and stops pass through
    4. Guardrails       staleness, price drift, rate limits
    5. Size clamping    daily change, notional, turnover budget
    6. Model target      the order itself, once nothing above touched it
"""

from __future__ import annotations

from .rules import (
    apply_size_clamping,
    check_guardrails,
    check_halt,
    check_minimum_hold,
    check_reentry_lockout,
    check_stop_loss,
)
from .types import AccountState, ConstraintConfig, Decision, MarketState, OrderRequest, Verdict


def evaluate_order(
    order: OrderRequest,
    account: AccountState,
    market: MarketState,
    config: ConstraintConfig,
    halt_reason: str | None = None,
) -> Decision:
    decision = check_halt(order, halt_reason)
    if decision is not None:
        return decision

    decision = check_stop_loss(order)
    if decision is not None:
        return decision

    decision = check_reentry_lockout(order, account, config, market.now)
    if decision is not None:
        return decision

    decision = check_minimum_hold(order, account, config, market.now)
    if decision is not None:
        return decision

    decision = check_guardrails(order, market, account, config)
    if decision is not None:
        return decision

    decision = apply_size_clamping(order, account)
    if decision is not None:
        if decision.verdict is Verdict.REJECTED:
            return decision
        order = decision.order  # clamped order continues to model target
        return Decision(
            verdict=Verdict.CLAMPED,
            rule="model_target",
            reason=decision.reason,
            order=order,
        )

    return Decision(
        verdict=Verdict.APPROVED,
        rule="model_target",
        reason="passed all constraints unmodified",
        order=order,
    )
