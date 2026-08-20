"""Markov regime-switching model over a return series.

A hidden Markov model (Baum-Welch / forward-backward, numerically
stabilized with per-step scaling) with a pluggable per-state emission
distribution:

  * ``gaussian`` - each state emits returns ~ N(mu, sigma).
  * ``jump``     - each state emits returns from a two-component mixture,
                   a base N(mu, sigma) diffusion plus a low-probability
                   jump component N(mu + jump_mu, jump_sigma), fit with a
                   nested EM step inside each M-step.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.stats import norm

_EPS = 1e-12


@dataclass
class GaussianEmission:
    mu: np.ndarray
    sigma: np.ndarray

    @classmethod
    def initialize(cls, x: np.ndarray, n_states: int, rng: np.random.Generator) -> "GaussianEmission":
        quantiles = np.linspace(0, 1, n_states + 2)[1:-1]
        mu = np.quantile(x, quantiles)
        sigma = np.full(n_states, x.std() + _EPS)
        return cls(mu=mu, sigma=sigma)

    def pdf(self, x: np.ndarray) -> np.ndarray:
        """Returns an (n_samples, n_states) matrix of emission likelihoods."""
        sigma = np.maximum(self.sigma, _EPS)
        return norm.pdf(x[:, None], loc=self.mu[None, :], scale=sigma[None, :])

    def m_step(self, x: np.ndarray, gamma: np.ndarray) -> None:
        """gamma: (n_samples, n_states) state responsibilities."""
        weights = gamma.sum(axis=0) + _EPS
        self.mu = (gamma * x[:, None]).sum(axis=0) / weights
        var = (gamma * (x[:, None] - self.mu[None, :]) ** 2).sum(axis=0) / weights
        self.sigma = np.sqrt(np.maximum(var, _EPS))


@dataclass
class JumpDiffusionEmission:
    mu: np.ndarray
    sigma: np.ndarray
    jump_mu: np.ndarray
    jump_sigma: np.ndarray
    jump_prob: np.ndarray

    @classmethod
    def initialize(cls, x: np.ndarray, n_states: int, rng: np.random.Generator) -> "JumpDiffusionEmission":
        base = GaussianEmission.initialize(x, n_states, rng)
        return cls(
            mu=base.mu.copy(),
            sigma=base.sigma.copy(),
            jump_mu=np.full(n_states, -3.0 * x.std()),
            jump_sigma=np.full(n_states, 3.0 * x.std() + _EPS),
            jump_prob=np.full(n_states, 0.05),
        )

    def pdf(self, x: np.ndarray) -> np.ndarray:
        base = norm.pdf(x[:, None], loc=self.mu[None, :], scale=np.maximum(self.sigma, _EPS)[None, :])
        jump = norm.pdf(
            x[:, None], loc=(self.mu + self.jump_mu)[None, :], scale=np.maximum(self.jump_sigma, _EPS)[None, :]
        )
        p = self.jump_prob[None, :]
        return (1 - p) * base + p * jump

    def m_step(self, x: np.ndarray, gamma: np.ndarray) -> None:
        """Nested EM: for each state, split its responsibility mass between
        the base and jump components, then re-estimate both."""
        n_states = gamma.shape[1]
        state_weight = gamma.sum(axis=0) + _EPS

        base_pdf = norm.pdf(x[:, None], loc=self.mu[None, :], scale=np.maximum(self.sigma, _EPS)[None, :])
        jump_pdf = norm.pdf(
            x[:, None], loc=(self.mu + self.jump_mu)[None, :], scale=np.maximum(self.jump_sigma, _EPS)[None, :]
        )
        p = self.jump_prob[None, :]
        mix = (1 - p) * base_pdf + p * jump_pdf + _EPS
        base_resp = gamma * (1 - p) * base_pdf / mix
        jump_resp = gamma * p * jump_pdf / mix

        base_w = base_resp.sum(axis=0) + _EPS
        jump_w = jump_resp.sum(axis=0) + _EPS

        new_mu = (base_resp * x[:, None]).sum(axis=0) / base_w
        new_sigma = np.sqrt(np.maximum((base_resp * (x[:, None] - new_mu[None, :]) ** 2).sum(axis=0) / base_w, _EPS))

        jump_center = (jump_resp * x[:, None]).sum(axis=0) / jump_w
        new_jump_mu = jump_center - new_mu
        new_jump_sigma = np.sqrt(
            np.maximum((jump_resp * (x[:, None] - jump_center[None, :]) ** 2).sum(axis=0) / jump_w, _EPS)
        )

        self.mu = new_mu
        self.sigma = new_sigma
        self.jump_mu = new_jump_mu
        self.jump_sigma = np.maximum(new_jump_sigma, new_sigma * 1.5)  # jumps stay wider than the base regime
        self.jump_prob = np.clip(jump_w / state_weight, 0.01, 0.4)


EMISSION_TYPES = {
    "gaussian": GaussianEmission,
    "jump": JumpDiffusionEmission,
}


@dataclass
class FitResult:
    log_likelihoods: list[float] = field(default_factory=list)
    n_iter: int = 0
    converged: bool = False


class RegimeModel:
    """Hidden Markov regime model fit via Baum-Welch."""

    def __init__(
        self,
        n_states: int = 3,
        emission: str = "gaussian",
        n_iter: int = 150,
        tol: float = 1e-6,
        seed: int | None = None,
    ):
        if emission not in EMISSION_TYPES:
            raise ValueError(f"unknown emission type {emission!r}, expected one of {list(EMISSION_TYPES)}")
        self.n_states = n_states
        self.emission_type = emission
        self.n_iter = n_iter
        self.tol = tol
        self.rng = np.random.default_rng(seed)

        self.transition: np.ndarray | None = None  # (n_states, n_states)
        self.initial: np.ndarray | None = None  # (n_states,)
        self.emission_: GaussianEmission | JumpDiffusionEmission | None = None
        self.fit_result: FitResult | None = None

    def _forward_backward(self, likelihood: np.ndarray):
        """likelihood: (n_samples, n_states) emission likelihoods.

        Returns (gamma, xi_sum, log_likelihood) using scaled forward-backward.
        """
        n_samples, n_states = likelihood.shape
        alpha = np.zeros((n_samples, n_states))
        c = np.zeros(n_samples)

        alpha[0] = self.initial * likelihood[0]
        c[0] = alpha[0].sum() + _EPS
        alpha[0] /= c[0]

        for t in range(1, n_samples):
            alpha[t] = (alpha[t - 1] @ self.transition) * likelihood[t]
            c[t] = alpha[t].sum() + _EPS
            alpha[t] /= c[t]

        beta = np.zeros((n_samples, n_states))
        beta[-1] = 1.0
        for t in range(n_samples - 2, -1, -1):
            beta[t] = (self.transition @ (likelihood[t + 1] * beta[t + 1])) / c[t + 1]

        gamma = alpha * beta
        gamma /= gamma.sum(axis=1, keepdims=True) + _EPS

        xi_sum = np.zeros((n_states, n_states))
        for t in range(n_samples - 1):
            num = (alpha[t][:, None] * self.transition) * (likelihood[t + 1] * beta[t + 1])[None, :]
            xi_sum += num / c[t + 1]

        log_likelihood = np.log(c).sum()
        return gamma, xi_sum, log_likelihood

    def fit(self, returns: np.ndarray) -> "RegimeModel":
        x = np.asarray(returns, dtype=float)
        if x.ndim != 1 or x.size < self.n_states * 5:
            raise ValueError("returns must be a 1-D array with enough observations to fit n_states regimes")

        n_states = self.n_states
        self.initial = np.full(n_states, 1.0 / n_states)
        self.transition = np.full((n_states, n_states), 1.0 / n_states)
        emission_cls = EMISSION_TYPES[self.emission_type]
        self.emission_ = emission_cls.initialize(x, n_states, self.rng)

        result = FitResult()
        prev_ll = -np.inf
        for i in range(self.n_iter):
            likelihood = self.emission_.pdf(x)
            gamma, xi_sum, log_likelihood = self._forward_backward(likelihood)

            self.initial = gamma[0] / (gamma[0].sum() + _EPS)
            self.transition = xi_sum / (xi_sum.sum(axis=1, keepdims=True) + _EPS)
            self.emission_.m_step(x, gamma)

            result.log_likelihoods.append(float(log_likelihood))
            result.n_iter = i + 1
            if abs(log_likelihood - prev_ll) < self.tol:
                result.converged = True
                break
            prev_ll = log_likelihood

        self.fit_result = result
        return self

    def _check_fitted(self) -> None:
        if self.transition is None or self.emission_ is None:
            raise RuntimeError("RegimeModel must be fit() before use")

    def predict_proba(self, returns: np.ndarray) -> np.ndarray:
        """State posterior probabilities for each observation, (n_samples, n_states)."""
        self._check_fitted()
        x = np.asarray(returns, dtype=float)
        likelihood = self.emission_.pdf(x)
        gamma, _, _ = self._forward_backward(likelihood)
        return gamma

    def predict_state(self, returns: np.ndarray) -> np.ndarray:
        """Most likely state per observation (argmax posterior)."""
        return self.predict_proba(returns).argmax(axis=1)

    def state_means(self) -> np.ndarray:
        """Mean return per state, used to rank regimes (e.g. bull/neutral/bear)."""
        self._check_fitted()
        return np.asarray(self.emission_.mu)
