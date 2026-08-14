import pytest

from lib import features
from lib.pricefeed import InsufficientData

CONFIG = {"model": {"fast_window": 2, "slow_window": 4, "vol_lookback": 3}}


def _bars(closes):
    return [
        {"date": f"2024-01-{i+1:02d}", "open": c, "high": c, "low": c, "close": c, "volume": 100}
        for i, c in enumerate(closes)
    ]


def test_raises_when_not_enough_bars():
    with pytest.raises(InsufficientData):
        features.compute(_bars([1, 2, 3]), CONFIG)


def test_computes_sma_and_momentum():
    closes = [100, 101, 102, 103, 104]
    result = features.compute(_bars(closes), CONFIG)
    assert result["sma_fast"] == pytest.approx((103 + 104) / 2)
    assert result["sma_slow"] == pytest.approx((101 + 102 + 103 + 104) / 4)
    assert result["momentum"] > 0
    assert result["as_of_date"] == "2024-01-05"
    assert result["close"] == 104
