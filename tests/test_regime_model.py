import numpy as np
import pytest

from src.data import synthetic_regime_series
from src.regime_model import RegimeModel


@pytest.mark.parametrize("emission", ["gaussian", "jump"])
def test_fit_produces_valid_posteriors(emission):
    series, _ = synthetic_regime_series(n=800, n_states=2, seed=1)
    model = RegimeModel(n_states=2, emission=emission, n_iter=40, seed=1).fit(series.returns)

    proba = model.predict_proba(series.returns)
    assert proba.shape == (len(series.returns), 2)
    np.testing.assert_allclose(proba.sum(axis=1), 1.0, atol=1e-6)
    assert np.isfinite(proba).all()


def test_gaussian_recovers_separated_regimes():
    series, true_states = synthetic_regime_series(n=2000, n_states=2, self_transition_prob=0.98, seed=2)
    model = RegimeModel(n_states=2, emission="gaussian", seed=2).fit(series.returns)

    means = model.state_means()
    assert means.max() - means.min() > 0.001  # regimes should be distinguishable

    predicted = model.predict_state(series.returns)
    # predicted labels may be permuted relative to true_states; check agreement
    # under both possible label mappings and take the better one
    agree_direct = (predicted == true_states).mean()
    agree_flipped = (predicted == (1 - true_states)).mean()
    assert max(agree_direct, agree_flipped) > 0.7


def test_transition_matrix_is_row_stochastic():
    series, _ = synthetic_regime_series(n=500, n_states=3, seed=3)
    model = RegimeModel(n_states=3, emission="gaussian", n_iter=30, seed=3).fit(series.returns)
    np.testing.assert_allclose(model.transition.sum(axis=1), 1.0, atol=1e-6)


def test_state_means_length_matches_n_states():
    series, _ = synthetic_regime_series(n=500, n_states=4, seed=4)
    model = RegimeModel(n_states=4, emission="jump", n_iter=20, seed=4).fit(series.returns)
    assert model.state_means().shape == (4,)


def test_unknown_emission_raises():
    with pytest.raises(ValueError):
        RegimeModel(emission="not-a-real-emission")


def test_predict_before_fit_raises():
    model = RegimeModel()
    with pytest.raises(RuntimeError):
        model.predict_state(np.array([0.01, -0.01, 0.02]))


def test_fit_requires_enough_observations():
    model = RegimeModel(n_states=5)
    with pytest.raises(ValueError):
        model.fit(np.array([0.01, 0.02]))
