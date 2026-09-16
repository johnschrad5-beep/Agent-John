# Agent-John
Agent John

## Order constraint pipeline

`order_constraints/` gates a proposed order through seven rules, evaluated in
priority order — each stage can short-circuit everything below it:

0. **Halt** — the kill switch. Overrides everything below, stop-loss included.
1. **Stop-loss** — overrides everything below, including the hold and the size cap.
2. **Re-entry lockout** — blocks new entries after a stop-out.
3. **Minimum hold** — blocks reductions only; adds and stops pass through.
4. **Guardrails** — staleness, price drift, rate limits.
5. **Size clamping** — daily change, notional, turnover budget.
6. **Model target** — the order itself, once nothing above touched it.

The engine is stateless: callers supply an `AccountState` (positions, last
stop-out times, recent order times, budgets), a `MarketState` (quote price,
quote time, now) and an optional `halt_reason` on each call to `evaluate_order`.
It reads no files of its own — `src/execution.py` reads `state/HALT` and passes
the reason in.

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

## Markov regime strategy

A regime-switching trading system built on top of `order_constraints`:
`src/regime_model.py` fits a hidden Markov model (Baum-Welch) over daily log
returns with either `gaussian` or `jump` (jump-diffusion mixture) emissions,
`src/backtest.py` turns fitted regimes into a long-only exposure signal and
backtests it, and `scripts/` wires that signal to a real Robinhood account
through the constraint pipeline above.

```
# 1. Install
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Prove the model works before it touches an account
pytest -q                              # all tests must pass
python -m src.cli backtest --model jump --states 3

# 3. Get the runner its own token (opens a browser; desktop required)
python3 scripts/rh_auth.py
python3 scripts/rh_auth.py --status    # confirm expiry

# 4. Verify the connection. Read-only plus one order review. Places nothing.
python3 scripts/rh_probe.py --account <your-account-number> --ticker SPY

# 5. Alert mode. Journals what it would do, sends nothing. Run for months.
./scripts/daily.sh SPY alert

# 6. Live, but reviewed and not placed
python3 scripts/halt.py status         # must be clear
python3 scripts/pin_config.py          # config must be pinned
python3 scripts/run_signal.py --ticker SPY
python3 scripts/run_execute.py --ticker SPY --mode dry-run --account <your-account-number>

# 7. Live
python3 scripts/run_execute.py --ticker SPY --mode live --account <your-account-number>
```

See `RUNBOOK.md` for day-to-day operation (pre-flight checks, exit codes,
clearing a halt, reconciling after a broker exception, changing a risk limit)
and `INVARIANTS.md` for the properties the design depends on.

**Steps 3, 4, 6 and 7 place real orders or authenticate a real brokerage
session and must be run by you, on your own machine, with your own
credentials** — an automated agent cannot complete Robinhood's device-approval
login flow and should not be trusted to click "confirm" on a live order
without you present.

### Architecture

- `src/regime_model.py` — HMM fit via scaled forward-backward, pluggable
  `gaussian` / `jump` emissions.
- `src/backtest.py` — maps fitted regimes to `[0, 1]` long-only exposure by
  rank of state mean return, simulates the equity curve, reports
  CAGR/Sharpe/max drawdown.
- `src/data.py` — `fetch_closes` (yfinance, needs network) and
  `synthetic_regime_series` (deterministic, Markov-persistent synthetic data;
  used by every test and as a CLI fallback).
- `src/broker.py` — `RobinhoodBroker`, a thin wrapper over `robin_stocks`
  behind a small `BrokerClient` protocol so `src/execution.py` can be tested
  against `tests/fakes.FakeBroker` without touching a real account.
- `src/state_store.py` — file-backed `StateStore` (`state/account_state.json`:
  positions, stop-out history, recent order times, daily notional traded,
  with daily rollover) plus the two append-only journals, `SignalJournal`
  (`journal/signals.jsonl`) and `OrderJournal` (`journal/orders.jsonl`). Both
  stamp every record with `config_hash` and `git_revision`.
- `src/killswitch.py` — `state/HALT`. Presence halts everything; reading it
  fails closed, so a hand-written note or an unreadable file still halts.
- `src/provenance.py` — the `config_hash` / `git_revision` stamp.
- `src/paths.py` — repo-root-anchored locations for `state/HALT` and
  `guardrails.json`, so a cron job's working directory can't point them
  somewhere else.
- `src/execution.py` — turns the latest journaled signal plus live broker
  state into an `OrderRequest`, sizing it against `MRS_STRATEGY_CAPITAL` and
  checking for a stop-loss (`MRS_STOP_LOSS_PCT` drawdown from the recorded
  entry price) before the model's target exposure is even considered, then
  gates it through `order_constraints.evaluate_order`.
- `scripts/rh_auth.py` / `rh_probe.py` / `run_signal.py` / `daily.sh` /
  `run_execute.py` / `halt.py` / `pin_config.py` — the standalone, cron-able
  CLI entry points shown above.
  `run_execute.py --mode live` requires the authenticated account number to
  match `--account` and requires typing `y` at an interactive prompt in
  addition to passing every constraint rule — there is no unattended live
  path.

### Configuration

All risk limits are environment variables (see `src/config.py` for
defaults): `MRS_LOCKOUT_HOURS`, `MRS_MIN_HOLD_HOURS`,
`MRS_MAX_QUOTE_STALENESS_SEC`, `MRS_MAX_PRICE_DRIFT_PCT`,
`MRS_RATE_LIMIT_WINDOW_MIN`, `MRS_RATE_LIMIT_MAX_ORDERS`,
`MRS_DAILY_NOTIONAL_LIMIT`, `MRS_MAX_ORDER_NOTIONAL`, `MRS_TURNOVER_BUDGET`,
`MRS_STRATEGY_CAPITAL`, `MRS_STOP_LOSS_PCT`, `MRS_MIN_TRADE_NOTIONAL`.
Robinhood credentials come from `ROBINHOOD_USERNAME` / `ROBINHOOD_PASSWORD`
env vars (or an interactive prompt) — never hardcode them.

The effective configuration is hashed and pinned in `guardrails.json`. If the
pin disagrees with the config that is actually loaded, **every order is
blocked** — a limit change is inert until you accept it deliberately with
`python3 scripts/pin_config.py --write`. Nothing in the signal or execute path
updates the pin on its own.

### Safety mechanisms

| Mechanism | Effect |
|---|---|
| `state/HALT` | Checked before any broker call, including authentication. Overrides every rule, stop-loss included. `scripts/halt.py` |
| `guardrails.json` | Blocks all orders while the config hash is unpinned. `scripts/pin_config.py` |
| Signal/execution split | The executor imports no model code and computes no target. Enforced by a test. |
| Append-only journals | Every signal, decision and submission attempt, stamped with config hash and git revision. |
| Halt on broker error | Any broker exception engages `state/HALT` instead of retrying; account state is not updated, since the order may have landed. |
| Interactive confirmation | `--mode live` requires typing `y`, re-checked against the kill switch. No unattended live path. |
