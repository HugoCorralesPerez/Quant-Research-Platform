"""Scenario analysis: what would this portfolio lose if…"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from qrp.core.errors import ConfigError
from qrp.portfolio.estimators import correlation, nearest_psd


def shock_loss(weights: np.ndarray, shocks: np.ndarray) -> float:
    """Instant price moves applied to the current holdings."""
    if (shocks < -1).any():
        raise ConfigError("a price cannot fall by more than 100 %")
    return float(weights @ shocks)


def worst_windows(
    returns: pd.DataFrame, weights: np.ndarray, horizons: tuple[int, ...] = (1, 5, 21, 63)
) -> list[dict[str, Any]]:
    """Worst historical result of holding today's weights over each horizon, without rebalancing."""
    growth = (1 + returns.to_numpy()).cumprod(axis=0)
    growth = np.vstack([np.ones(growth.shape[1]), growth])
    out = []
    for h in horizons:
        if len(growth) <= h + 1:
            continue
        window = growth[h:] / growth[:-h] - 1
        pnl = window @ weights
        i = int(np.argmin(pnl))
        out.append(
            {
                "bars": h,
                "loss": float(pnl[i]),
                "start": returns.index[i].isoformat(),
                "end": returns.index[i + h - 1].isoformat(),
                "by_asset": (window[i] * weights).tolist(),
            }
        )
    return out


def stressed_covariance(
    cov: np.ndarray, volatility_multiplier: float, correlation_stress: float
) -> np.ndarray:
    """Scale volatilities and move every correlation towards 1 by the given fraction."""
    if not 0 <= correlation_stress <= 1:
        raise ConfigError("the correlation stress must be between 0 and 1")
    if volatility_multiplier <= 0:
        raise ConfigError("the volatility multiplier must be positive")
    sd = np.sqrt(np.diag(cov)) * volatility_multiplier
    corr = correlation(cov) * (1 - correlation_stress) + correlation_stress
    np.fill_diagonal(corr, 1.0)
    return nearest_psd(np.outer(sd, sd) * corr)


def stress_table(
    weights: np.ndarray, cov: np.ndarray, ppy: float, level: float = 0.95
) -> list[dict[str, Any]]:
    z = float(stats.norm.ppf(level))
    cases = [
        ("Current estimates", 1.0, 0.0),
        ("Volatility × 1.5", 1.5, 0.0),
        ("Volatility × 2", 2.0, 0.0),
        ("Correlations half way to 1", 1.0, 0.5),
        ("Volatility × 2 and correlations half way to 1", 2.0, 0.5),
    ]
    out = []
    for name, vol, corr in cases:
        stressed = stressed_covariance(cov, vol, corr)
        annual = float(np.sqrt(weights @ stressed @ weights))
        out.append({"name": name, "volatility": annual, "var": z * annual / np.sqrt(ppy)})
    return out
