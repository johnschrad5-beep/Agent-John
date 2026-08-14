"""Feature computation. This and lib/model.py are the only places with judgment --
run_execute.py must never import either."""
import math

from lib.pricefeed import InsufficientData


def _sma(closes, window):
    return sum(closes[-window:]) / window


def _log_returns(closes):
    return [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]


def _stdev(values):
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return math.sqrt(var)


def compute(bars, config):
    model_cfg = config["model"]
    fast_window = model_cfg["fast_window"]
    slow_window = model_cfg["slow_window"]
    vol_lookback = model_cfg["vol_lookback"]

    needed = max(slow_window, vol_lookback + 1)
    if len(bars) < needed:
        raise InsufficientData(
            f"need {needed} bars, have {len(bars)}"
        )

    closes = [b["close"] for b in bars]
    sma_fast = _sma(closes, fast_window)
    sma_slow = _sma(closes, slow_window)
    momentum = sma_fast / sma_slow - 1.0

    returns = _log_returns(closes[-(vol_lookback + 1):])
    daily_vol = _stdev(returns)
    annualized_vol = daily_vol * math.sqrt(252)

    momentum_z = momentum / daily_vol if daily_vol > 0 else 0.0

    return {
        "as_of_date": bars[-1]["date"],
        "close": closes[-1],
        "sma_fast": sma_fast,
        "sma_slow": sma_slow,
        "momentum": momentum,
        "daily_vol": daily_vol,
        "annualized_vol": annualized_vol,
        "momentum_z": momentum_z,
    }
