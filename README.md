# Agent-John
Agent John

## Order constraint pipeline

`order_constraints/` gates a proposed order through six rules, evaluated in
priority order — each stage can short-circuit everything below it:

1. **Stop-loss** — overrides everything below, including the hold and the size cap.
2. **Re-entry lockout** — blocks new entries after a stop-out.
3. **Minimum hold** — blocks reductions only; adds and stops pass through.
4. **Guardrails** — staleness, price drift, rate limits.
5. **Size clamping** — daily change, notional, turnover budget.
6. **Model target** — the order itself, once nothing above touched it.

The engine is stateless: callers supply an `AccountState` (positions, last
stop-out times, recent order times, budgets) and `MarketState` (quote price,
quote time, now) on each call to `evaluate_order`.

```python
from datetime import datetime, timedelta
from order_constraints import (
    Action, AccountState, ConstraintConfig, MarketState, OrderRequest, evaluate_order,
)

decision = evaluate_order(
    order=OrderRequest(symbol="AAPL", action=Action.OPEN, quantity=10, price=100, notional=1000),
    account=AccountState(),
    market=MarketState(quote_price=100, quote_time=datetime.now(), now=datetime.now()),
    config=ConstraintConfig(
        lockout_period=timedelta(hours=1),
        min_hold=timedelta(minutes=30),
        max_quote_staleness=timedelta(seconds=10),
        max_price_drift_pct=0.01,
        rate_limit_window=timedelta(minutes=1),
        rate_limit_max_orders=5,
    ),
)
print(decision.verdict, decision.rule, decision.order)
```

Run tests with `python3 -m pytest`.
