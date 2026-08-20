import numpy as np

from src.data import synthetic_regime_series


def test_synthetic_series_is_deterministic_with_seed():
    s1, states1 = synthetic_regime_series(n=300, seed=42)
    s2, states2 = synthetic_regime_series(n=300, seed=42)
    np.testing.assert_array_equal(s1.closes, s2.closes)
    np.testing.assert_array_equal(states1, states2)


def test_synthetic_series_shapes():
    series, states = synthetic_regime_series(n=400, n_states=3, seed=0)
    assert series.closes.shape == (400,)
    assert series.dates.shape == (400,)
    assert series.returns.shape == (399,)
    assert states.shape == (399,)


def test_synthetic_prices_stay_positive():
    series, _ = synthetic_regime_series(n=2000, seed=7)
    assert (series.closes > 0).all()


def test_different_seeds_diverge():
    s1, _ = synthetic_regime_series(n=300, seed=1)
    s2, _ = synthetic_regime_series(n=300, seed=2)
    assert not np.allclose(s1.closes, s2.closes)
