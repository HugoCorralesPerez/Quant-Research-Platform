"""Return and covariance estimates. All of them use only the rows they are given."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from sklearn.covariance import LedoitWolf

from qrp.core.errors import ConfigError
from qrp.core.types import Bars

MeanMethod = Literal["historical", "bayes_stein", "equal"]
CovMethod = Literal["sample", "ledoit_wolf", "ewma"]


def returns_matrix(bars: list[Bars]) -> pd.DataFrame:
    """Simple returns on the dates shared by every asset.

    Using common dates means a return may span several sessions of an asset that trades more often,
    but every row covers the same interval for all assets, which covariance requires.
    """
    prices = pd.concat([b.close.rename(b.symbol) for b in bars], axis=1, join="inner").dropna()
    if len(prices) < 3:
        raise ConfigError("the assets share fewer than three dates")
    if (prices <= 0).to_numpy().any():
        raise ConfigError("percentage returns need positive prices")
    return prices.pct_change(fill_method=None).iloc[1:]


def nearest_psd(cov: np.ndarray, floor: float = 1e-10) -> np.ndarray:
    """Clip eigenvalues so that rounding never yields a negative variance."""
    values, vectors = np.linalg.eigh((cov + cov.T) / 2)
    limit = floor * max(values.max(), 1e-300)
    if values.min() >= limit:
        return (cov + cov.T) / 2
    return (vectors * np.maximum(values, limit)) @ vectors.T


def covariance(
    returns: np.ndarray, ppy: float, method: CovMethod = "sample", decay: float = 0.94
) -> np.ndarray:
    """Annualised covariance matrix."""
    r = np.asarray(returns, dtype=float)
    if len(r) < 2:
        raise ConfigError("the covariance needs at least two returns")
    if method == "sample":
        cov = np.atleast_2d(np.cov(r, rowvar=False, ddof=1))
    elif method == "ledoit_wolf":
        cov = LedoitWolf().fit(r).covariance_
    else:
        weights = decay ** np.arange(len(r) - 1, -1, -1)
        weights /= weights.sum()
        centred = r - weights @ r
        cov = (centred * weights[:, None]).T @ centred
    return nearest_psd(cov) * ppy


def expected_returns(
    returns: np.ndarray,
    ppy: float,
    method: MeanMethod = "historical",
    cov: np.ndarray | None = None,
) -> np.ndarray:
    """Annualised arithmetic expected returns.

    `bayes_stein` shrinks the sample means towards the return of the minimum-variance portfolio
    (Jorion, 1986). `equal` assumes that all assets have the same expected return.
    """
    r = np.asarray(returns, dtype=float)
    mean = r.mean(axis=0)
    if method == "historical":
        return mean * ppy
    if method == "equal":
        return np.full(r.shape[1], mean.mean() * ppy)
    t, n = r.shape
    sigma = covariance(r, 1.0) if cov is None else cov / ppy
    inverse = np.linalg.inv(sigma)
    ones = np.ones(n)
    target = float(ones @ inverse @ mean / (ones @ inverse @ ones))
    gap = mean - target
    distance = float(gap @ inverse @ gap)
    intensity = (n + 2) / ((n + 2) + t * distance)
    return ((1 - intensity) * mean + intensity * target) * ppy


def correlation(cov: np.ndarray) -> np.ndarray:
    sd = np.sqrt(np.diag(cov))
    out = cov / np.outer(sd, sd)
    np.fill_diagonal(out, 1.0)
    return np.clip(out, -1.0, 1.0)
