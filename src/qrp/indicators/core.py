"""Technical indicators.

Conventions shared by every function:

* Input and output are aligned on the same index. The value at bar t uses bars up to and including t.
* Values are NaN until enough history exists. Nothing is back-filled.
* Recursive averages are seeded with the simple mean of their first window (the convention of Wilder
  and TA-Lib), so results do not depend on an arbitrary first price.
* A missing input makes the affected window NaN instead of being skipped.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.signal import lfilter

from qrp.core.errors import ConfigError


def _window(n: int, minimum: int = 1) -> int:
    if isinstance(n, bool) or int(n) != n or n < minimum:
        raise ConfigError(f"the window must be an integer of at least {minimum}, got {n}")
    return int(n)


def _recursive(x: pd.Series, n: int, alpha: float) -> pd.Series:
    """y_t = alpha * x_t + (1 - alpha) * y_{t-1}, seeded with mean(x_1..x_n) at bar n."""
    values = x.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    finite = np.flatnonzero(np.isfinite(values))
    if len(finite) == 0:
        return pd.Series(out, index=x.index)
    first = int(finite[0])
    tail = values[first:]
    if len(tail) < n:
        return pd.Series(out, index=x.index)
    seed = tail[:n].mean()  # NaN if the seed window has a hole, which then propagates on purpose
    out[first + n - 1] = seed
    if len(tail) > n:
        y, _ = lfilter([alpha], [1.0, -(1.0 - alpha)], tail[n:], zi=[(1.0 - alpha) * seed])
        out[first + n :] = y
    return pd.Series(out, index=x.index)


# -- trend -------------------------------------------------------------------------------------------


def sma(x: pd.Series, n: int) -> pd.Series:
    n = _window(n)
    return x.rolling(n, min_periods=n).mean()


def ema(x: pd.Series, n: int) -> pd.Series:
    n = _window(n)
    return _recursive(x, n, 2.0 / (n + 1.0))


def wma(x: pd.Series, n: int) -> pd.Series:
    n = _window(n)
    weights = np.arange(1, n + 1, dtype=float)
    weights /= weights.sum()
    values = x.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) >= n:
        out[n - 1 :] = np.lib.stride_tricks.sliding_window_view(values, n) @ weights
    return pd.Series(out, index=x.index)


def macd(x: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    if fast >= slow:
        raise ConfigError("MACD needs a fast window shorter than the slow window")
    line = ema(x, fast) - ema(x, slow)
    sig = ema(line, signal)
    return pd.DataFrame({"macd": line, "signal": sig, "histogram": line - sig})


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev = close.shift(1)
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(
        axis=1, skipna=False
    )
    return tr  # the first bar has no previous close and stays NaN


def wilder(x: pd.Series, n: int) -> pd.Series:
    n = _window(n)
    return _recursive(x, n, 1.0 / n)


def atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    return wilder(true_range(high, low, close), n)


def adx(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.DataFrame:
    n = _window(n, 2)
    up, down = high.diff(), -low.diff()
    plus = up.where((up > down) & (up > 0), 0.0).where(up.notna())
    minus = down.where((down > up) & (down > 0), 0.0).where(down.notna())
    tr = wilder(true_range(high, low, close), n)
    plus_di = 100 * wilder(plus, n) / tr.where(tr > 0)
    minus_di = 100 * wilder(minus, n) / tr.where(tr > 0)
    total = plus_di + minus_di
    dx = (100 * (plus_di - minus_di).abs() / total.where(total > 0)).where(total != 0, 0.0)
    dx = dx.where(total.notna())
    return pd.DataFrame({"adx": wilder(dx, n), "plus_di": plus_di, "minus_di": minus_di})


# -- momentum ----------------------------------------------------------------------------------------


def rsi(x: pd.Series, n: int = 14) -> pd.Series:
    n = _window(n)
    delta = x.diff()
    gain = wilder(delta.clip(lower=0.0), n)
    loss = wilder(-delta.clip(upper=0.0), n)
    total = gain + loss
    out = 100.0 * gain / total.where(total > 0)
    return out.where(total != 0, 50.0).where(total.notna())  # no movement at all is neutral


def _range_position(
    high: pd.Series, low: pd.Series, close: pd.Series, n: int
) -> tuple[pd.Series, pd.Series, pd.Series]:
    n = _window(n)
    top = high.rolling(n, min_periods=n).max()
    bottom = low.rolling(n, min_periods=n).min()
    return top, bottom, (top - bottom)


def stochastic(
    high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14, smooth: int = 3, d: int = 3
) -> pd.DataFrame:
    _, bottom, span = _range_position(high, low, close, n)
    raw = (
        (100.0 * (close - bottom) / span.where(span > 0)).where(span != 0, 50.0).where(span.notna())
    )
    k = sma(raw, smooth)
    return pd.DataFrame({"k": k, "d": sma(k, d)})


def williams_r(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    top, _, span = _range_position(high, low, close, n)
    return (
        (-100.0 * (top - close) / span.where(span > 0)).where(span != 0, -50.0).where(span.notna())
    )


def roc(x: pd.Series, n: int = 12) -> pd.Series:
    n = _window(n)
    prev = x.shift(n)
    return 100.0 * (x / prev.where(prev > 0) - 1.0)


# -- volatility --------------------------------------------------------------------------------------


def rolling_std(x: pd.Series, n: int = 20, ddof: int = 1) -> pd.Series:
    n = _window(n, 2)
    values = x.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) >= n:
        # Recomputed per window: the running update used by pandas drifts on long, large-valued series.
        out[n - 1 :] = np.lib.stride_tricks.sliding_window_view(values, n).std(axis=1, ddof=ddof)
    return pd.Series(out, index=x.index)


def bollinger(x: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    if k <= 0:
        raise ConfigError("the Bollinger multiplier must be positive")
    mid = sma(x, n)
    sd = rolling_std(x, n, ddof=0)
    upper, lower = mid + k * sd, mid - k * sd
    width = upper - lower
    return pd.DataFrame(
        {
            "middle": mid,
            "upper": upper,
            "lower": lower,
            "percent_b": (x - lower) / width.where(width > 0),
            "bandwidth": width / mid.where(mid != 0),
        }
    )


def log_returns(x: pd.Series) -> pd.Series:
    return np.log(x.where(x > 0)).diff()


def historical_volatility(x: pd.Series, n: int = 20, ppy: float = 252.0) -> pd.Series:
    return rolling_std(log_returns(x), n) * np.sqrt(ppy)


# -- volume ------------------------------------------------------------------------------------------


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    direction = np.sign(close.diff())
    flow = (direction * volume).fillna(0.0)
    out = flow.cumsum()
    return out.where(volume.notna() & close.notna())


def vwap(
    high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series, n: int = 20
) -> pd.Series:
    """Rolling VWAP of the typical price over n bars."""
    n = _window(n)
    typical = (high + low + close) / 3.0
    num = (typical * volume).rolling(n, min_periods=n).sum()
    den = volume.rolling(n, min_periods=n).sum()
    return num / den.where(den > 0)


def session_vwap(high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series) -> pd.Series:
    """VWAP that restarts every UTC day. Only meaningful for intraday bars."""
    typical = (high + low + close) / 3.0
    day = pd.DatetimeIndex(close.index).normalize()
    num = (typical * volume).groupby(day).cumsum()
    den = volume.groupby(day).cumsum()
    return num / den.where(den > 0)


def volume_ma(volume: pd.Series, n: int = 20) -> pd.Series:
    return sma(volume, n)


# -- performance-type --------------------------------------------------------------------------------


def drawdown(x: pd.Series) -> pd.Series:
    return x / x.cummax() - 1.0


def rolling_return(x: pd.Series, n: int = 21) -> pd.Series:
    n = _window(n)
    prev = x.shift(n)
    return x / prev.where(prev > 0) - 1.0


def rolling_sharpe(x: pd.Series, n: int = 63, ppy: float = 252.0, rf: float = 0.0) -> pd.Series:
    """Sharpe ratio of the simple returns of x over the last n bars. rf is an annual rate."""
    r = x.pct_change(fill_method=None) - ((1.0 + rf) ** (1.0 / ppy) - 1.0)
    sd = rolling_std(r, n)
    return sma(r, n) / sd.where(sd > 1e-12) * np.sqrt(ppy)


def rolling_correlation(x: pd.Series, y: pd.Series, n: int = 63) -> pd.Series:
    """Correlation of the simple returns of two price series, on their common dates."""
    n = _window(n, 3)
    both = pd.concat([x, y], axis=1, join="inner").dropna()
    returns = both.pct_change(fill_method=None)
    return returns.iloc[:, 0].rolling(n, min_periods=n).corr(returns.iloc[:, 1])
