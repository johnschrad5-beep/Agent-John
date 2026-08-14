"""Turns features into a target position. Deliberately simple and inspectable:
a moving-average-momentum z-score, squashed into a weight and a probability.
"""
import math

MODEL_VERSION = "sma-momentum-v1"


def _sigmoid(x):
    return 1.0 / (1.0 + math.exp(-x))


def compute_signal(features, config):
    model_cfg = config["model"]
    z_scale = model_cfg["z_scale"]
    max_weight = model_cfg["max_weight"]
    long_only = model_cfg.get("long_only", True)

    z = features["momentum_z"]
    raw_weight = z / z_scale
    target_weight = max(-max_weight, min(max_weight, raw_weight))
    if long_only:
        target_weight = max(0.0, target_weight)

    probability = _sigmoid(z)

    return {
        "model_version": MODEL_VERSION,
        "target_weight": target_weight,
        "probability": probability,
    }
