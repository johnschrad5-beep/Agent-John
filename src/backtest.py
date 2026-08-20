"""Backtests a regime model's implied long-only exposure over a price series."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .regime_model import RegimeModel


@dataclass
class BacktestMetrics:
    total_return: float
    cagr: float
    annualized_vol: float
    sharpe: float
    max_drawdown: float
    n_trades: int
    win_rate: float


@dataclass
class BacktestResult:
    equity_curve: np.ndarray
    positions: np.ndarray  # target exposure per day, aligned to returns
    states: np.ndarray
    metrics: BacktestMetrics
    model: RegimeModel


def states_to_exposure(state_means: np.ndarray) -> np.ndarray:
    """Ranks states by mean return and maps them onto [0, 1] long-only exposure,
    highest-mean state fully long, lowest fully flat."""
    order = np.argsort(state_means)  # ascending: worst state first
    n_states = len(state_means)
    exposure_by_rank = np.linspace(0.0, 1.0, n_states)
    exposure = np.zeros(n_states)
    exposure[order] = exposure_by_rank
    return exposure


def run_backtest(
    returns: np.ndarray,
    n_states: int = 3,
    emission: str = "gaussian",
    cost_bps: float = 5.0,
    trading_days_per_year: int = 252,
    seed: int | None = 0,
) -> BacktestResult:
    x = np.asarray(returns, dtype=float)
    model = RegimeModel(n_states=n_states, emission=emission, seed=seed).fit(x)
    states = model.predict_state(x)
    exposure_map = states_to_exposure(model.state_means())
    raw_exposure = exposure_map[states]

    # lag by one day: today's exposure is decided using yesterday's regime call
    positions = np.concatenate([[0.0], raw_exposure[:-1]])

    turnover = np.abs(np.diff(positions, prepend=0.0))
    costs = turnover * (cost_bps / 10_000.0)
    strategy_returns = positions * x - costs

    equity_curve = np.cumprod(1.0 + strategy_returns)
    total_return = float(equity_curve[-1] - 1.0)
    n_days = len(x)
    years = n_days / trading_days_per_year
    cagr = float(equity_curve[-1] ** (1 / years) - 1.0) if years > 0 else 0.0

    ann_vol = float(np.std(strategy_returns) * np.sqrt(trading_days_per_year))
    sharpe = float(np.mean(strategy_returns) / (np.std(strategy_returns) + 1e-12) * np.sqrt(trading_days_per_year))

    running_max = np.maximum.accumulate(equity_curve)
    drawdown = equity_curve / running_max - 1.0
    max_drawdown = float(drawdown.min())

    trades = turnover > 1e-9
    n_trades = int(trades.sum())
    active_days = strategy_returns[positions > 0]
    win_rate = float((active_days > 0).mean()) if len(active_days) else 0.0

    metrics = BacktestMetrics(
        total_return=total_return,
        cagr=cagr,
        annualized_vol=ann_vol,
        sharpe=sharpe,
        max_drawdown=max_drawdown,
        n_trades=n_trades,
        win_rate=win_rate,
    )
    return BacktestResult(
        equity_curve=equity_curve,
        positions=positions,
        states=states,
        metrics=metrics,
        model=model,
    )
