from lib import model


def _config(**overrides):
    cfg = {
        "model": {
            "fast_window": 20,
            "slow_window": 100,
            "vol_lookback": 20,
            "z_scale": 2.0,
            "max_weight": 1.0,
            "long_only": True,
        }
    }
    cfg["model"].update(overrides)
    return cfg


def test_positive_momentum_gives_positive_weight():
    features = {"momentum_z": 1.0}
    signal = model.compute_signal(features, _config())
    assert signal["target_weight"] > 0
    assert 0.5 < signal["probability"] < 1.0


def test_weight_is_clamped_to_max():
    features = {"momentum_z": 100.0}
    signal = model.compute_signal(features, _config(max_weight=0.5))
    assert signal["target_weight"] == 0.5


def test_long_only_floors_negative_weight_at_zero():
    features = {"momentum_z": -5.0}
    signal = model.compute_signal(features, _config(long_only=True))
    assert signal["target_weight"] == 0.0


def test_long_short_allows_negative_weight():
    features = {"momentum_z": -1.0}
    signal = model.compute_signal(features, _config(long_only=False))
    assert signal["target_weight"] < 0
