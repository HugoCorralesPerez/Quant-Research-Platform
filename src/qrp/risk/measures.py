"""Risk measures for a portfolio of assets with fixed weights."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import stats

from qrp.analytics.metrics import historical_cvar, historical_var
from qrp.core.errors import ConfigError


def normal_var(returns: np.ndarray, level: float = 0.95) -> float:
    z = stats.norm.ppf(1 - level)
    return float(-(returns.mean() + z * returns.std(ddof=1)))


def normal_cvar(returns: np.ndarray, level: float = 0.95) -> float:
    z = stats.norm.ppf(1 - level)
    return float(-(returns.mean() - returns.std(ddof=1) * stats.norm.pdf(z) / (1 - level)))


def cornish_fisher_var(returns: np.ndarray, level: float = 0.95) -> float | None:
    """Normal VaR corrected for skewness and kurtosis.

    The expansion is only a valid quantile function for moderate moments. Outside that region
    (Maillard, 2012) it can rank risks backwards, so None is returned.
    """
    z = float(stats.norm.ppf(1 - level))
    s, k = float(stats.skew(returns)), float(stats.kurtosis(returns))
    grid = np.linspace(-3, 3, 121)
    slope = 1 + grid * s / 3 + (3 * grid**2 - 3) * k / 24 - (6 * grid**2 - 5) * s**2 / 36
    if (slope <= 0).any():
        return None
    adjusted = z + (z**2 - 1) * s / 6 + (z**3 - 3 * z) * k / 24 - (2 * z**3 - 5 * z) * s**2 / 36
    return float(-(returns.mean() + adjusted * returns.std(ddof=1)))


def var_table(
    returns: np.ndarray, levels: tuple[float, ...] = (0.95, 0.99)
) -> list[dict[str, Any]]:
    out = []
    for level in levels:
        tail = len(returns) * (1 - level)
        out.append(
            {
                "level": level,
                "historical_var": historical_var(returns, level),
                "historical_cvar": historical_cvar(returns, level),
                "normal_var": normal_var(returns, level),
                "normal_cvar": normal_cvar(returns, level),
                "cornish_fisher_var": cornish_fisher_var(returns, level),
                "tail_observations": round(tail, 1),
                "reliable": tail >= 5,
            }
        )
    return out


def kupiec_test(exceptions: int, observations: int, level: float) -> dict[str, float | None]:
    """Likelihood-ratio test that the share of VaR breaches equals 1 − level (Kupiec, 1995)."""
    p = 1 - level
    x, t = exceptions, observations
    if t == 0:
        return {"statistic": None, "p_value": None}

    def log_likelihood(q: float) -> float:
        a = (t - x) * np.log(1 - q) if t > x else 0.0
        b = x * np.log(q) if x else 0.0
        return float(a + b)

    observed = x / t
    alternative = 0.0 if x in (0, t) else log_likelihood(observed)
    lr = max(-2 * (log_likelihood(p) - alternative), 0.0)
    return {"statistic": lr, "p_value": float(stats.chi2.sf(lr, 1))}


def var_backtest(
    returns: np.ndarray, level: float = 0.95, window: int = 250
) -> dict[str, Any] | None:
    """Compare each return with the historical VaR of the `window` returns before it."""
    r = np.asarray(returns, dtype=float)
    if len(r) <= window + 20:
        return None
    history = np.lib.stride_tricks.sliding_window_view(r, window)[:-1]
    threshold = np.quantile(history, 1 - level, axis=1)
    realised = r[window:]
    breaches = realised < threshold
    test = kupiec_test(int(breaches.sum()), len(realised), level)
    return {
        "level": level,
        "window": window,
        "observations": len(realised),
        "expected": len(realised) * (1 - level),
        "breaches": int(breaches.sum()),
        **test,
        "var": (-threshold).tolist(),
        "breach_positions": (np.flatnonzero(breaches) + window).tolist(),
    }


def risk_decomposition(
    weights: np.ndarray, cov: np.ndarray, level: float = 0.95
) -> list[dict[str, float]]:
    """Euler decomposition. Contributions add up to the volatility and to the zero-mean normal VaR."""
    variance = float(weights @ cov @ weights)
    if variance <= 0:
        raise ConfigError("the portfolio has no risk to decompose")
    vol = np.sqrt(variance)
    marginal = cov @ weights / vol
    z = float(stats.norm.ppf(level))
    return [
        {
            "weight": float(w),
            "standalone_volatility": float(np.sqrt(cov[i, i])),
            "marginal": float(marginal[i]),
            "contribution": float(w * marginal[i]),
            "share": float(w * marginal[i] / vol),
            "component_var": float(w * marginal[i] * z),
        }
        for i, w in enumerate(weights)
    ]


def concentration(weights: np.ndarray) -> dict[str, float]:
    gross = float(np.abs(weights).sum())
    share = np.abs(weights) / gross if gross else np.zeros_like(weights)
    hhi = float(np.sum(share**2))
    return {
        "gross_exposure": gross,
        "net_exposure": float(weights.sum()),
        "largest_position": float(np.abs(weights).max()),
        "hhi": hhi,
        "effective_assets": 1 / hhi if hhi else 0.0,
    }
