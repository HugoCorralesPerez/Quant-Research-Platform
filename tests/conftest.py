from __future__ import annotations

import os
import tempfile

# Set before qrp reads its settings: tests must never touch the user's data directory.
os.environ["QRP_DATA_DIR"] = tempfile.mkdtemp(prefix="qrp-tests-")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np
import pandas as pd
import pytest

from qrp.core.types import AssetClass, Bars, Frequency, PriceBasis


def make_bars(
    close: list[float] | np.ndarray,
    open_: list[float] | np.ndarray | None = None,
    high: list[float] | np.ndarray | None = None,
    low: list[float] | np.ndarray | None = None,
    volume: list[float] | np.ndarray | None = None,
    *,
    start: str = "2020-01-01",
    symbol: str = "TEST",
    asset_class: AssetClass = AssetClass.CRYPTO,
    close_only: bool = False,
    ppy: float | None = None,
) -> Bars:
    """Daily bars with explicit values, on consecutive calendar days."""
    c = np.asarray(close, dtype=float)
    o = c if open_ is None else np.asarray(open_, dtype=float)
    h = np.maximum(o, c) if high is None else np.asarray(high, dtype=float)
    lo = np.minimum(o, c) if low is None else np.asarray(low, dtype=float)
    v = np.full(len(c), 1000.0) if volume is None else np.asarray(volume, dtype=float)
    index = pd.date_range(start, periods=len(c), freq="D", tz="UTC", name="timestamp").as_unit("ns")
    frame = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": v}, index=index)
    return Bars(
        symbol=symbol,
        frame=frame,
        frequency=Frequency.DAY_1,
        asset_class=asset_class,
        price_basis=PriceBasis.NOT_APPLICABLE,
        close_only=close_only,
        has_volume=not close_only,
        ppy=ppy,
    )


def random_bars(
    n: int = 400, seed: int = 0, vol: float = 0.015, symbol: str = "RND", start: str = "2020-01-01"
) -> Bars:
    """Random OHLCV with gaps between close and next open, and consistent highs and lows."""
    rng = np.random.default_rng(seed)
    gap = rng.normal(0, vol / 3, n)
    body = rng.normal(0.0002, vol, n)
    close = 100 * np.exp(np.cumsum(gap + body))
    open_ = close / np.exp(body)
    high = np.maximum(open_, close) * np.exp(np.abs(rng.normal(0, vol / 2, n)))
    low = np.minimum(open_, close) * np.exp(-np.abs(rng.normal(0, vol / 2, n)))
    volume = rng.lognormal(10, 0.4, n).round()
    return make_bars(close, open_, high, low, volume, symbol=symbol, start=start)


@pytest.fixture
def bars() -> Bars:
    return random_bars()
