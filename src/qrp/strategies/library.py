"""Built-in strategies."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from qrp.core.types import Bars
from qrp.indicators import core
from qrp.indicators.registry import Param
from qrp.strategies.base import Strategy, hold_between

P = dict[str, Any]
_SHORT = Param("allow_short", 0, 0, 1, description="Also take short positions")


def _combine(long: pd.Series, short: pd.Series, allow_short: int) -> pd.Series:
    return long - short if allow_short else long


def _buy_and_hold(b: Bars, _: P) -> pd.Series:
    return pd.Series(1.0, index=b.index).where(b.close.notna())


def _random_timing(b: Bars, p: P) -> pd.Series:
    """Markov chain with the requested average exposure and holding period."""
    rng = np.random.default_rng(int(p["seed"]))
    exposure, hold = p["exposure"], p["mean_holding"]
    leave = 1.0 / hold
    enter = min(1.0, leave * exposure / max(1.0 - exposure, 1e-9))
    draws = rng.random(len(b))
    state = float(draws[0] < exposure) if len(b) else 0.0
    out = np.empty(len(b))
    for i, u in enumerate(draws):
        if i:
            state = (0.0 if u < leave else 1.0) if state else (1.0 if u < enter else 0.0)
        out[i] = state
    return pd.Series(out, index=b.index)


def _ma_crossover(b: Bars, p: P) -> pd.Series:
    average = core.ema if p["use_ema"] else core.sma
    fast, slow = average(b.close, p["fast"]), average(b.close, p["slow"])
    above = (fast > slow).astype(float)
    signal = above if not p["allow_short"] else above - (fast < slow).astype(float)
    return signal.where(fast.notna() & slow.notna())


def _rsi_reversion(b: Bars, p: P) -> pd.Series:
    r = core.rsi(b.close, p["n"])
    ok = r.notna()
    long = hold_between(r < p["oversold"], r > p["exit_level"], ok)
    short = hold_between(r > 100 - p["oversold"], r < 100 - p["exit_level"], ok)
    return _combine(long, short, p["allow_short"])


def _bollinger_reversion(b: Bars, p: P) -> pd.Series:
    bands = core.bollinger(b.close, p["n"], p["k"])
    ok = bands["middle"].notna()
    long = hold_between(b.close < bands["lower"], b.close >= bands["middle"], ok)
    short = hold_between(b.close > bands["upper"], b.close <= bands["middle"], ok)
    return _combine(long, short, p["allow_short"])


def _momentum(b: Bars, p: P) -> pd.Series:
    past = b.close.shift(p["skip"])
    r = core.rolling_return(past, p["lookback"])
    threshold = p["threshold"] / 100.0
    signal = (r > threshold).astype(float)
    if p["allow_short"]:
        signal = signal - (r < -threshold).astype(float)
    return signal.where(r.notna())


def _trend_following(b: Bars, p: P) -> pd.Series:
    # Channels end at the previous bar, so today's close is compared with a level known yesterday.
    prev = b.close.shift(1)
    enter_high = prev.rolling(p["entry"], min_periods=p["entry"]).max()
    enter_low = prev.rolling(p["entry"], min_periods=p["entry"]).min()
    exit_low = prev.rolling(p["exit"], min_periods=p["exit"]).min()
    exit_high = prev.rolling(p["exit"], min_periods=p["exit"]).max()
    ok = enter_high.notna()
    long = hold_between(b.close > enter_high, b.close < exit_low, ok)
    short = hold_between(b.close < enter_low, b.close > exit_high, ok)
    return _combine(long, short, p["allow_short"])


def _volatility_breakout(b: Bars, p: P) -> pd.Series:
    change = b.close.diff()
    sigma = core.rolling_std(change, p["n"]).shift(1)
    trend = core.sma(b.close, p["n"])
    ok = sigma.notna()
    long = hold_between(change > p["k"] * sigma, b.close < trend, ok)
    short = hold_between(change < -p["k"] * sigma, b.close > trend, ok)
    return _combine(long, short, p["allow_short"])


_COMMON_LIMITS = [
    "Parameters chosen by looking at past results tend to disappoint out of sample.",
    "One asset and a few dozen trades give weak statistical evidence.",
]

STRATEGIES: dict[str, Strategy] = {
    s.id: s
    for s in [
        Strategy(
            "buy_and_hold",
            "Buy and Hold",
            "reference",
            "Buys on the first available bar and never sells.",
            "Holding the asset earns its risk premium, if it has one.",
            ["Enter long on the first bar.", "Never exit."],
            ["Carries the full drawdown of the asset."],
            ["It is a reference, not a timing strategy."],
            _buy_and_hold,
            lambda p: 1,
        ),
        Strategy(
            "random_timing",
            "Random Timing",
            "reference",
            "Switches between long and flat at random, with a chosen average exposure and holding period.",
            "None. It shows what luck alone produces at a similar exposure.",
            ["Each bar, leave or enter with fixed probabilities set by the two parameters."],
            ["Same costs as any strategy with that turnover."],
            ["One seed is one draw; compare against many seeds."],
            _random_timing,
            lambda p: 1,
            [
                Param(
                    "exposure",
                    0.5,
                    0.05,
                    0.95,
                    integer=False,
                    description="Average share of time invested",
                ),
                Param("mean_holding", 60, 2, 1000, description="Average holding period in bars"),
                Param("seed", 1, 0, 2**31 - 1, description="Random seed"),
            ],
        ),
        Strategy(
            "ma_crossover",
            "Moving Average Crossover",
            "trend",
            "Long while a fast moving average is above a slow one.",
            "Prices trend for longer than chance would allow, so the sign of a smoothed trend carries information about the next move.",
            ["Long while MA(fast) > MA(slow).", "Flat otherwise, or short if allowed."],
            [
                "Repeated small losses when the market moves sideways.",
                "Late entry and exit around sharp reversals.",
            ],
            _COMMON_LIMITS,
            _ma_crossover,
            lambda p: p["slow"],
            [
                Param("fast", 50, 1, 500, description="Fast window"),
                Param("slow", 200, 2, 1000, description="Slow window"),
                Param(
                    "use_ema", 0, 0, 1, description="Exponential averages instead of simple ones"
                ),
                _SHORT,
            ],
            lambda p: (
                "the fast window must be shorter than the slow window"
                if p["fast"] >= p["slow"]
                else None
            ),
        ),
        Strategy(
            "rsi_reversion",
            "RSI Mean Reversion",
            "mean_reversion",
            "Buys after sharp falls measured by the RSI and sells once it recovers.",
            "Short-term selling overshoots and partly reverses.",
            [
                "Enter long when RSI(n) < oversold.",
                "Exit when RSI(n) > exit level.",
                "If shorts are allowed, the rules are mirrored around 50.",
            ],
            ["Buys into persistent declines.", "Losses are unbounded without a stop."],
            _COMMON_LIMITS,
            _rsi_reversion,
            lambda p: p["n"] + 1,
            [
                Param("n", 14, 2, 200, description="RSI window"),
                Param("oversold", 30, 1, 49, integer=False, description="Entry level"),
                Param("exit_level", 50, 2, 99, integer=False, description="Exit level"),
                _SHORT,
            ],
            lambda p: (
                "the exit level must be above the entry level"
                if p["exit_level"] <= p["oversold"]
                else None
            ),
        ),
        Strategy(
            "bollinger_reversion",
            "Bollinger Bands Mean Reversion",
            "mean_reversion",
            "Buys closes below the lower band and exits at the middle band.",
            "Moves of several standard deviations away from the recent mean tend to be followed by a return towards it.",
            ["Enter long when close < SMA(n) − k·σ(n).", "Exit when close ≥ SMA(n)."],
            [
                "Volatility expands exactly when trends start, so entries can be early.",
                "Losses are unbounded without a stop.",
            ],
            _COMMON_LIMITS,
            _bollinger_reversion,
            lambda p: p["n"],
            [
                Param("n", 20, 2, 500, description="Band window"),
                Param(
                    "k", 2.0, 0.5, 5, integer=False, description="Band width in standard deviations"
                ),
                _SHORT,
            ],
        ),
        Strategy(
            "momentum",
            "Momentum",
            "momentum",
            "Long when the return over a long lookback, skipping the most recent bars, is positive.",
            "Assets that rose over the past months keep rising over the next ones (time-series momentum).",
            [
                "r = C(t − skip) / C(t − skip − lookback) − 1.",
                "Long while r > threshold.",
                "Flat otherwise, or short if allowed.",
            ],
            ["Sharp losses when trends reverse."],
            _COMMON_LIMITS,
            _momentum,
            lambda p: p["lookback"] + p["skip"] + 1,
            [
                Param("lookback", 252, 5, 1000, description="Return window"),
                Param("skip", 21, 0, 100, description="Most recent bars ignored"),
                Param("threshold", 0.0, 0, 50, integer=False, description="Minimum return in %"),
                _SHORT,
            ],
        ),
        Strategy(
            "trend_following",
            "Trend Following",
            "trend",
            "Channel breakout: enters at new highs and exits at new lows of a shorter window.",
            "A close above the highest close of the last months marks the start of a trend worth following.",
            [
                "Enter long when close > highest close of the previous `entry` bars.",
                "Exit when close < lowest close of the previous `exit` bars.",
            ],
            ["Many false breakouts in quiet markets.", "Profits depend on a few large trades."],
            _COMMON_LIMITS,
            _trend_following,
            lambda p: p["entry"] + 1,
            [
                Param("entry", 100, 5, 500, description="Entry channel"),
                Param("exit", 50, 2, 500, description="Exit channel"),
                _SHORT,
            ],
            lambda p: (
                "the exit channel cannot be longer than the entry channel"
                if p["exit"] > p["entry"]
                else None
            ),
        ),
        Strategy(
            "volatility_breakout",
            "Volatility Breakout",
            "breakout",
            "Enters after a one-bar move that is large compared with recent volatility.",
            "Unusually large moves carry information and continue in the same direction.",
            [
                "Enter long when C(t) − C(t−1) > k·σ of the previous n changes.",
                "Exit when close < SMA(n).",
            ],
            ["Large moves are also where slippage is worst.", "News spikes often reverse."],
            [*_COMMON_LIMITS, "Slippage is modelled as constant, which flatters this strategy."],
            _volatility_breakout,
            lambda p: p["n"] + 2,
            [
                Param("n", 20, 5, 500, description="Volatility and trend window"),
                Param("k", 2.0, 0.5, 6, integer=False, description="Breakout size in σ"),
                _SHORT,
            ],
        ),
    ]
}
