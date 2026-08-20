"""Historical price data sources.

``fetch_closes`` hits Yahoo Finance via yfinance for live use (network
required). ``synthetic_regime_series`` generates a deterministic,
Markov-persistent regime series with no network dependency, used by tests
and as a CLI fallback when no ticker/network is available.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class PriceSeries:
    dates: np.ndarray  # datetime64[D]
    closes: np.ndarray  # float

    @property
    def returns(self) -> np.ndarray:
        return np.diff(np.log(self.closes))


def fetch_closes(ticker: str, period: str = "5y", interval: str = "1d") -> PriceSeries:
    import yfinance as yf

    df = yf.Ticker(ticker).history(period=period, interval=interval)
    if df.empty:
        raise ValueError(f"no price data returned for {ticker!r}")
    dates = df.index.values.astype("datetime64[D]")
    closes = df["Close"].to_numpy(dtype=float)
    return PriceSeries(dates=dates, closes=closes)


def synthetic_regime_series(
    n: int = 1500,
    n_states: int = 3,
    self_transition_prob: float = 0.97,
    seed: int | None = 0,
    start_price: float = 100.0,
) -> tuple[PriceSeries, np.ndarray]:
    """Generates a Markov-persistent regime series for tests/offline demos.

    Returns (PriceSeries, true_state_labels) where true_state_labels has
    length n-1 (aligned with PriceSeries.returns).
    """
    rng = np.random.default_rng(seed)

    off_diag = (1 - self_transition_prob) / max(n_states - 1, 1)
    transition = np.full((n_states, n_states), off_diag)
    np.fill_diagonal(transition, self_transition_prob)

    # spread state means/vols from bullish/calm to bearish/volatile
    mus = np.linspace(0.0015, -0.0025, n_states)
    sigmas = np.linspace(0.006, 0.022, n_states)

    states = np.zeros(n, dtype=int)
    states[0] = rng.integers(n_states)
    for t in range(1, n):
        states[t] = rng.choice(n_states, p=transition[states[t - 1]])

    log_returns = rng.normal(mus[states], sigmas[states])
    log_returns[0] = 0.0
    closes = start_price * np.exp(np.cumsum(log_returns))
    dates = (np.datetime64("2020-01-01") + np.arange(n)).astype("datetime64[D]")

    return PriceSeries(dates=dates, closes=closes), states[1:]
