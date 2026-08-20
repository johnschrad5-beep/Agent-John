import numpy as np
import pytest

from src.backtest import run_backtest, states_to_exposure
from src.data import synthetic_regime_series


def test_states_to_exposure_ranks_ascending():
    exposure = states_to_exposure(np.array([0.001, -0.002, 0.0005]))
    # state 1 (lowest mean) -> 0.0, state 2 (mid) -> 0.5, state 0 (highest) -> 1.0
    assert exposure[1] == 0.0
    assert exposure[0] == 1.0
    assert 0.0 < exposure[2] < 1.0


def test_states_to_exposure_bounds():
    exposure = states_to_exposure(np.array([0.01, -0.01, 0.02, -0.02]))
    assert exposure.min() == 0.0
    assert exposure.max() == 1.0


def test_run_backtest_produces_consistent_shapes():
    series, _ = synthetic_regime_series(n=1000, n_states=3, seed=5)
    result = run_backtest(series.returns, n_states=3, emission="gaussian", seed=5)
    n = len(series.returns)
    assert result.equity_curve.shape == (n,)
    assert result.positions.shape == (n,)
    assert result.states.shape == (n,)
    assert (result.positions >= 0).all() and (result.positions <= 1).all()


def test_equity_curve_starts_near_one():
    series, _ = synthetic_regime_series(n=1000, seed=5)
    result = run_backtest(series.returns, seed=5)
    assert result.positions[0] == 0.0  # first day always flat (lagged signal)
    assert result.equity_curve[0] == pytest.approx(1.0, abs=1e-9)


def test_max_drawdown_is_non_positive():
    series, _ = synthetic_regime_series(n=1000, seed=6)
    result = run_backtest(series.returns, seed=6)
    assert result.metrics.max_drawdown <= 0.0


def test_no_trading_costs_beat_or_match_cost_case():
    series, _ = synthetic_regime_series(n=1200, seed=8)
    free = run_backtest(series.returns, cost_bps=0.0, seed=8)
    costly = run_backtest(series.returns, cost_bps=50.0, seed=8)
    assert free.metrics.total_return >= costly.metrics.total_return
