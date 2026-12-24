"""Statistical tools for notebooks. Each returns a table and states what it tests."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from statsmodels.stats.diagnostic import acorr_ljungbox, het_arch
from statsmodels.tsa.stattools import acf, adfuller


def returns(prices: pd.Series, n: int = 1) -> pd.Series:
    """Simple returns over n bars."""
    return prices.pct_change(n, fill_method=None).rename("return")


def summary(series: pd.Series, ppy: float = 252.0) -> pd.DataFrame:
    """Moments of a return series, with a Jarque-Bera test of normality."""
    r = series.dropna()
    jb = stats.jarque_bera(r)
    rows = {
        "observations": len(r),
        "annual mean": r.mean() * ppy,
        "annual volatility": r.std() * np.sqrt(ppy),
        "t-statistic of the mean": r.mean() / (r.std() / np.sqrt(len(r))),
        "skewness": stats.skew(r, bias=False),
        "excess kurtosis": stats.kurtosis(r, bias=False),
        "minimum": r.min(),
        "maximum": r.max(),
        "Jarque-Bera p-value": jb.pvalue,
    }
    return pd.DataFrame({"value": rows})


def stationarity(series: pd.Series) -> pd.DataFrame:
    """Augmented Dickey-Fuller test. A small p-value rejects a unit root."""
    stat, p, lags, n, critical, _ = adfuller(series.dropna(), autolag="AIC")
    rows = {
        "ADF statistic": stat,
        "p-value": p,
        "lags": lags,
        "observations": n,
        "critical 5 %": critical["5%"],
    }
    return pd.DataFrame({"value": rows})


def autocorrelation(series: pd.Series, lags: int = 20) -> pd.DataFrame:
    """Autocorrelations with their 95 % band under independence and Ljung-Box p-values."""
    x = series.dropna()
    values = acf(x, nlags=lags, fft=True)[1:]
    test = acorr_ljungbox(x, lags=lags)
    return pd.DataFrame(
        {
            "acf": values,
            "band_95": 1.96 / np.sqrt(len(x)),
            "ljung_box_p": test["lb_pvalue"].to_numpy(),
        },
        index=pd.RangeIndex(1, lags + 1, name="lag"),
    )


def arch_effect(series: pd.Series, lags: int = 10) -> pd.DataFrame:
    """Engle's test. A small p-value indicates volatility clustering."""
    stat, p, _, _ = het_arch(series.dropna(), nlags=lags)
    return pd.DataFrame({"value": {"LM statistic": stat, "p-value": p, "lags": lags}})


def regression(y: pd.Series, x: pd.Series | pd.DataFrame, hac_lags: int = 5) -> pd.DataFrame:
    """OLS with Newey-West standard errors, on the common dates."""
    data = pd.concat([y.rename("_y"), x], axis=1, join="inner").dropna()
    fit = sm.OLS(data["_y"], sm.add_constant(data.drop(columns="_y"))).fit(
        cov_type="HAC", cov_kwds={"maxlags": hac_lags}
    )
    out = pd.DataFrame(
        {"coefficient": fit.params, "std_error": fit.bse, "t": fit.tvalues, "p_value": fit.pvalues}
    )
    out.loc["R²", "coefficient"] = fit.rsquared
    return out


def forward_returns(signal: pd.Series, prices: pd.Series, horizon: int = 21) -> pd.DataFrame:
    """Average return over the next bars, grouped by the value of a signal.

    The return starts on the bar after the signal, matching how the engine would trade it. This looks
    at the future on purpose, to describe the past; never feed the result back into a signal.
    """
    future = prices.shift(-1 - horizon) / prices.shift(-1) - 1
    data = pd.concat([signal.rename("signal"), future.rename("future")], axis=1).dropna()
    g = data.groupby("signal")["future"]
    # Overlapping windows are not independent: divide the count by the horizon.
    effective = (g.count() / horizon).clip(lower=1)
    return pd.DataFrame(
        {
            "bars": g.count(),
            "mean": g.mean(),
            "median": g.median(),
            "hit_rate": g.apply(lambda v: (v > 0).mean()),
            "t_overlap_adjusted": g.mean() / (g.std() / np.sqrt(effective)),
        }
    )


TOOLS: dict[str, Callable[..., Any]] = {
    "returns": returns,
    "summary": summary,
    "stationarity": stationarity,
    "autocorrelation": autocorrelation,
    "arch_effect": arch_effect,
    "regression": regression,
    "forward_returns": forward_returns,
}
