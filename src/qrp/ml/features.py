"""Causal features and forward-looking labels for supervised learning on one asset."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from qrp.core.errors import ConfigError, DataError
from qrp.core.types import Bars
from qrp.indicators import core


@dataclass(frozen=True)
class Feature:
    id: str
    description: str
    compute: Callable[[Bars], pd.Series]
    needs_volume: bool = False
    needs_range: bool = False


def _log(b: Bars) -> pd.Series:
    return np.log(b.close.where(b.close > 0))


def _vol(b: Bars, n: int) -> pd.Series:
    return core.historical_volatility(b.close, n, b.periods_per_year)


def _range_position(b: Bars, n: int) -> pd.Series:
    top, bottom = b.close.rolling(n).max(), b.close.rolling(n).min()
    span = top - bottom
    return ((b.close - bottom) / span.where(span > 0)).where(span != 0, 0.5).where(span.notna())


def _lagged(n: int) -> Callable[[Bars], pd.Series]:
    return lambda b: _log(b).diff().shift(n)


FEATURES: dict[str, Feature] = {
    f.id: f
    for f in [
        Feature("ret_1", "Log return of the last bar", _lagged(0)),
        Feature("ret_1_lag1", "Log return one bar earlier", _lagged(1)),
        Feature("ret_1_lag2", "Log return two bars earlier", _lagged(2)),
        Feature("ret_5", "Log return over 5 bars", lambda b: _log(b).diff(5)),
        Feature("ret_21", "Log return over 21 bars", lambda b: _log(b).diff(21)),
        Feature("ret_63", "Log return over 63 bars", lambda b: _log(b).diff(63)),
        Feature("ret_252", "Log return over 252 bars", lambda b: _log(b).diff(252)),
        Feature("vol_5", "Annualised volatility, 5 bars", lambda b: _vol(b, 5)),
        Feature("vol_21", "Annualised volatility, 21 bars", lambda b: _vol(b, 21)),
        Feature("vol_63", "Annualised volatility, 63 bars", lambda b: _vol(b, 63)),
        Feature(
            "vol_ratio",
            "Volatility of 5 bars over volatility of 63",
            lambda b: _vol(b, 5) / _vol(b, 63).where(lambda v: v > 0),
        ),
        Feature("abs_ret_1", "Absolute log return of the last bar", lambda b: _log(b).diff().abs()),
        Feature(
            "rsi_14", "RSI of 14 bars, centred on zero", lambda b: core.rsi(b.close, 14) / 50 - 1
        ),
        Feature(
            "macd_norm",
            "MACD histogram over price",
            lambda b: core.macd(b.close)["histogram"] / b.close,
        ),
        Feature(
            "dist_sma_50",
            "Distance to the 50-bar average",
            lambda b: b.close / core.sma(b.close, 50) - 1,
        ),
        Feature(
            "dist_sma_200",
            "Distance to the 200-bar average",
            lambda b: b.close / core.sma(b.close, 200) - 1,
        ),
        Feature(
            "drawdown_252",
            "Distance to the highest close of 252 bars",
            lambda b: b.close / b.close.rolling(252).max() - 1,
        ),
        Feature(
            "range_pos_63",
            "Position inside the 63-bar range, 0 to 1",
            lambda b: _range_position(b, 63),
        ),
        Feature(
            "skew_63",
            "Skewness of the last 63 returns",
            lambda b: _log(b).diff().rolling(63).skew(),
        ),
        Feature(
            "volume_z",
            "Log volume against its 20-bar average",
            lambda b: np.log(
                b.frame["volume"].where(b.frame["volume"] > 0) / core.sma(b.frame["volume"], 20)
            ),
            needs_volume=True,
        ),
        Feature(
            "atr_pct",
            "14-bar ATR over price",
            lambda b: core.atr(b.frame["high"], b.frame["low"], b.close, 14) / b.close,
            needs_range=True,
        ),
    ]
}


def available(bars: Bars) -> list[str]:
    return [
        f.id
        for f in FEATURES.values()
        if not (f.needs_volume and not bars.has_volume) and not (f.needs_range and bars.close_only)
    ]


def build_features(bars: Bars, names: list[str]) -> pd.DataFrame:
    """Row t uses bars up to t."""
    unknown = [n for n in names if n not in FEATURES]
    if unknown:
        raise ConfigError(f"unknown features: {', '.join(unknown)}")
    missing = [n for n in names if n not in available(bars)]
    if missing:
        raise DataError(f"{bars.symbol} has no data for: {', '.join(missing)}")
    if (bars.close <= 0).any():
        raise DataError("the features use logarithms and need positive prices")
    return pd.DataFrame({n: FEATURES[n].compute(bars) for n in names}).astype(float)


def forward_return(bars: Bars, horizon: int) -> pd.Series:
    """Log return from the close of t to the close of t + horizon. Known only at t + horizon."""
    log = _log(bars)
    return log.shift(-horizon) - log


def forward_volatility(bars: Bars, horizon: int) -> pd.Series:
    """Annualised root mean square of the next `horizon` log returns."""
    squared = _log(bars).diff() ** 2
    return np.sqrt(squared.rolling(horizon).mean().shift(-horizon) * bars.periods_per_year)


def trailing_volatility(bars: Bars, n: int) -> pd.Series:
    """Same estimator as `forward_volatility`, over the past."""
    return np.sqrt((_log(bars).diff() ** 2).rolling(n).mean() * bars.periods_per_year)


def ewma_volatility(bars: Bars, decay: float = 0.94) -> pd.Series:
    """RiskMetrics recursion s²_t = λ s²_{t−1} + (1 − λ) r²_t."""
    squared = _log(bars).diff() ** 2
    return np.sqrt(
        squared.ewm(alpha=1 - decay, adjust=False, min_periods=20).mean() * bars.periods_per_year
    )
