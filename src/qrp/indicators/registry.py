"""Catalogue of indicators: parameters, formulas and how to compute them from Bars."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from qrp.core.errors import ConfigError, DataError
from qrp.core.types import Bars
from qrp.indicators import core


@dataclass(frozen=True)
class Param:
    name: str
    default: float
    minimum: float
    maximum: float
    integer: bool = True
    description: str = ""

    def validate(self, value: Any) -> float | int:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{self.name} must be a number, got {value!r}") from exc
        if not self.minimum <= number <= self.maximum:
            raise ConfigError(
                f"{self.name} must be between {self.minimum:g} and {self.maximum:g}, got {number:g}"
            )
        if self.integer:
            if number != int(number):
                raise ConfigError(f"{self.name} must be an integer, got {number:g}")
            return int(number)
        return number


@dataclass(frozen=True)
class Indicator:
    id: str
    name: str
    category: str
    formula: str
    outputs: list[str]
    compute: Callable[..., pd.Series | pd.DataFrame]
    warmup: Callable[[dict[str, Any]], int]
    params: list[Param] = field(default_factory=list)
    needs_range: bool = False  # needs a real high and low
    needs_volume: bool = False
    overlay: bool = False  # drawn on the price axis
    note: str = ""


def resolve_params(params: list[Param], given: dict[str, Any] | None) -> dict[str, Any]:
    given = given or {}
    unknown = set(given) - {p.name for p in params}
    if unknown:
        raise ConfigError(f"unknown parameters: {', '.join(sorted(unknown))}")
    return {p.name: p.validate(given.get(p.name, p.default)) for p in params}


def _n(default: int, minimum: int = 1, maximum: int = 1000) -> Param:
    return Param("n", default, minimum, maximum, description="Window in bars")


_C = "close"

INDICATORS: dict[str, Indicator] = {
    i.id: i
    for i in [
        Indicator(
            "sma",
            "Simple moving average",
            "trend",
            "SMA_t = (1/n) Σ_{i=0}^{n-1} C_{t-i}",
            ["sma"],
            lambda b, n: core.sma(b.close, n),
            lambda p: p["n"],
            [_n(20)],
            overlay=True,
        ),
        Indicator(
            "ema",
            "Exponential moving average",
            "trend",
            "EMA_t = α·C_t + (1−α)·EMA_{t−1},  α = 2/(n+1),  EMA_n = SMA_n",
            ["ema"],
            lambda b, n: core.ema(b.close, n),
            lambda p: p["n"],
            [_n(20)],
            overlay=True,
        ),
        Indicator(
            "wma",
            "Weighted moving average",
            "trend",
            "WMA_t = Σ_{i=0}^{n-1} (n−i)·C_{t−i} / (n(n+1)/2)",
            ["wma"],
            lambda b, n: core.wma(b.close, n),
            lambda p: p["n"],
            [_n(20)],
            overlay=True,
        ),
        Indicator(
            "macd",
            "MACD",
            "trend",
            "MACD = EMA_fast(C) − EMA_slow(C);  signal = EMA_s(MACD);  histogram = MACD − signal",
            ["macd", "signal", "histogram"],
            lambda b, fast, slow, signal: core.macd(b.close, fast, slow, signal),
            lambda p: p["slow"] + p["signal"] - 1,
            [Param("fast", 12, 1, 500), Param("slow", 26, 2, 1000), Param("signal", 9, 1, 500)],
        ),
        Indicator(
            "adx",
            "Average directional index",
            "trend",
            "±DI = 100·W_n(±DM)/ATR_n;  DX = 100·|+DI − −DI|/(+DI + −DI);  ADX = W_n(DX)",
            ["adx", "plus_di", "minus_di"],
            lambda b, n: core.adx(b.frame["high"], b.frame["low"], b.close, n),
            lambda p: 2 * p["n"],
            [_n(14, 2)],
            needs_range=True,
            note="W_n is Wilder smoothing, a recursive average with α = 1/n.",
        ),
        Indicator(
            "rsi",
            "Relative strength index",
            "momentum",
            "RSI = 100·G/(G+L),  G = W_n(max(ΔC,0)),  L = W_n(max(−ΔC,0))",
            ["rsi"],
            lambda b, n: core.rsi(b.close, n),
            lambda p: p["n"] + 1,
            [_n(14)],
        ),
        Indicator(
            "stochastic",
            "Stochastic oscillator",
            "momentum",
            "%K = SMA_s(100·(C − LL_n)/(HH_n − LL_n));  %D = SMA_d(%K)",
            ["k", "d"],
            lambda b, n, smooth, d: core.stochastic(
                b.frame["high"], b.frame["low"], b.close, n, smooth, d
            ),
            lambda p: p["n"] + p["smooth"] + p["d"] - 2,
            [_n(14), Param("smooth", 3, 1, 100), Param("d", 3, 1, 100)],
            needs_range=True,
        ),
        Indicator(
            "roc",
            "Rate of change",
            "momentum",
            "ROC_t = 100·(C_t/C_{t−n} − 1)",
            ["roc"],
            lambda b, n: core.roc(b.close, n),
            lambda p: p["n"] + 1,
            [_n(12)],
        ),
        Indicator(
            "williams_r",
            "Williams %R",
            "momentum",
            "%R = −100·(HH_n − C)/(HH_n − LL_n)",
            ["williams_r"],
            lambda b, n: core.williams_r(b.frame["high"], b.frame["low"], b.close, n),
            lambda p: p["n"],
            [_n(14)],
            needs_range=True,
        ),
        Indicator(
            "bollinger",
            "Bollinger Bands",
            "volatility",
            "middle = SMA_n;  upper, lower = middle ± k·σ_n (population σ);  %b = (C − lower)/(upper − lower)",
            ["middle", "upper", "lower", "percent_b", "bandwidth"],
            lambda b, n, k: core.bollinger(b.close, n, k),
            lambda p: p["n"],
            [_n(20, 2), Param("k", 2.0, 0.1, 10, integer=False, description="Band width in σ")],
            overlay=True,
        ),
        Indicator(
            "atr",
            "Average true range",
            "volatility",
            "TR = max(H−L, |H−C_{t−1}|, |L−C_{t−1}|);  ATR = W_n(TR)",
            ["atr"],
            lambda b, n: core.atr(b.frame["high"], b.frame["low"], b.close, n),
            lambda p: p["n"] + 1,
            [_n(14)],
            needs_range=True,
        ),
        Indicator(
            "hist_vol",
            "Historical volatility",
            "volatility",
            "HV = √ppy · stdev_n(ln(C_t/C_{t−1})),  sample stdev",
            ["hist_vol"],
            lambda b, n: core.historical_volatility(b.close, n, b.periods_per_year),
            lambda p: p["n"] + 1,
            [_n(20, 2)],
        ),
        Indicator(
            "std",
            "Standard deviation",
            "volatility",
            "σ_n = √(Σ(C − mean)²/(n−1))",
            ["std"],
            lambda b, n: core.rolling_std(b.close, n),
            lambda p: p["n"],
            [_n(20, 2)],
        ),
        Indicator(
            "obv",
            "On-balance volume",
            "volume",
            "OBV_t = OBV_{t−1} + sign(C_t − C_{t−1})·V_t",
            ["obv"],
            lambda b: core.obv(b.close, b.frame["volume"]),
            lambda p: 1,
            needs_volume=True,
            note="Its level depends on the first bar loaded; only its changes are meaningful.",
        ),
        Indicator(
            "vwap",
            "Rolling VWAP",
            "volume",
            "VWAP = Σ_n(TP·V)/Σ_n(V),  TP = (H+L+C)/3",
            ["vwap"],
            lambda b, n: core.vwap(b.frame["high"], b.frame["low"], b.close, b.frame["volume"], n),
            lambda p: p["n"],
            [_n(20)],
            needs_range=True,
            needs_volume=True,
            overlay=True,
        ),
        Indicator(
            "volume_ma",
            "Volume moving average",
            "volume",
            "VMA = SMA_n(V)",
            ["volume_ma"],
            lambda b, n: core.volume_ma(b.frame["volume"], n),
            lambda p: p["n"],
            [_n(20)],
            needs_volume=True,
        ),
        Indicator(
            "drawdown",
            "Drawdown",
            "performance",
            "DD_t = C_t / max_{s≤t} C_s − 1",
            ["drawdown"],
            lambda b: core.drawdown(b.close),
            lambda p: 1,
        ),
        Indicator(
            "rolling_return",
            "Rolling return",
            "performance",
            "R_t = C_t/C_{t−n} − 1",
            ["rolling_return"],
            lambda b, n: core.rolling_return(b.close, n),
            lambda p: p["n"] + 1,
            [_n(21)],
        ),
        Indicator(
            "rolling_sharpe",
            "Rolling Sharpe ratio",
            "performance",
            "SR = √ppy · mean_n(r − r_f)/stdev_n(r)",
            ["rolling_sharpe"],
            lambda b, n: core.rolling_sharpe(b.close, n, b.periods_per_year),
            lambda p: p["n"] + 1,
            [_n(63, 2)],
        ),
    ]
}


def compute(bars: Bars, indicator_id: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
    """Compute an indicator. Always returns a frame with the documented output columns."""
    spec = INDICATORS.get(indicator_id)
    if spec is None:
        raise ConfigError(f"unknown indicator {indicator_id!r}")
    if spec.needs_range and bars.close_only:
        raise DataError(f"{spec.name} needs high and low prices; {bars.symbol} only has closes")
    if spec.needs_volume and not bars.has_volume:
        raise DataError(f"{spec.name} needs volume; {bars.symbol} has none")
    result = spec.compute(bars, **resolve_params(spec.params, params))
    if isinstance(result, pd.Series):
        result = result.to_frame(spec.outputs[0])
    return result


def warmup(indicator_id: str, params: dict[str, Any] | None = None) -> int:
    """Bars needed before the last output is defined."""
    spec = INDICATORS[indicator_id]
    return int(spec.warmup(resolve_params(spec.params, params)))
