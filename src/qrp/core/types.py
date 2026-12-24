"""Shared vocabulary: frequencies, asset classes, price basis and the Bars container."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Self

import numpy as np
import pandas as pd

from qrp.core.errors import DataError

OHLCV = ["open", "high", "low", "close", "volume"]
CANONICAL_COLUMNS = [*OHLCV, "adj_close"]


class Frequency(StrEnum):
    MIN_1 = "1min"
    MIN_5 = "5min"
    MIN_15 = "15min"
    HOUR_1 = "1h"
    HOUR_4 = "4h"
    DAY_1 = "1d"
    WEEK_1 = "1w"
    MONTH_1 = "1mo"

    @property
    def is_intraday(self) -> bool:
        return self in {
            Frequency.MIN_1,
            Frequency.MIN_5,
            Frequency.MIN_15,
            Frequency.HOUR_1,
            Frequency.HOUR_4,
        }

    @property
    def minutes(self) -> int:
        """Nominal bar length in minutes. Used to order frequencies, not to place bars."""
        return {
            "1min": 1,
            "5min": 5,
            "15min": 15,
            "1h": 60,
            "4h": 240,
            "1d": 1440,
            "1w": 10080,
            "1mo": 43200,
        }[self.value]


class AssetClass(StrEnum):
    EQUITY = "equity"
    ETF = "etf"
    INDEX = "index"
    FX = "fx"
    CRYPTO = "crypto"
    COMMODITY = "commodity"


class PriceBasis(StrEnum):
    """What corporate-action adjustment the prices carry."""

    RAW = "raw"
    SPLIT_ADJUSTED = "split_adjusted"
    TOTAL_RETURN = "total_return"  # adjusted for splits and dividends
    NOT_APPLICABLE = "not_applicable"  # FX, crypto and spot commodities have no corporate actions
    UNKNOWN = "unknown"


class Origin(StrEnum):
    REAL = "real"
    SYNTHETIC = "synthetic"
    USER = "user"


# Trading days per year by asset class. The ECB publishes on TARGET business days (about 256 a year).
_DAYS_PER_YEAR = {
    AssetClass.EQUITY: 252,
    AssetClass.ETF: 252,
    AssetClass.INDEX: 252,
    AssetClass.FX: 256,
    AssetClass.CRYPTO: 365,
    AssetClass.COMMODITY: 252,
}
_SESSION_MINUTES = {
    AssetClass.EQUITY: 390,
    AssetClass.ETF: 390,
    AssetClass.INDEX: 390,
    AssetClass.FX: 1440,
    AssetClass.CRYPTO: 1440,
    AssetClass.COMMODITY: 1440,
}


def periods_per_year(frequency: Frequency, asset_class: AssetClass) -> float:
    """Annualisation factor for a bar frequency.

    Intraday factors assume a full session of the asset class; a dataset with a different session
    must override the value in its metadata.
    """
    if frequency is Frequency.MONTH_1:
        return 12.0
    if frequency is Frequency.WEEK_1:
        return 52.0
    days = _DAYS_PER_YEAR[asset_class]
    if frequency is Frequency.DAY_1:
        return float(days)
    return days * _SESSION_MINUTES[asset_class] / frequency.minutes


@dataclass(frozen=True)
class Bars:
    """One asset at one frequency.

    ``frame`` has a unique, increasing, UTC ``DatetimeIndex`` and the columns open, high, low,
    close, volume and optionally adj_close. A bar's label is its session date (daily and slower) or
    its opening time (intraday); in both cases the values are only known once the bar has closed.

    ``close_only`` marks series with a single price per bar. Their open, high and low are copies of
    the close kept for schema compatibility, and the engine must never treat them as traded prices.
    """

    symbol: str
    frame: pd.DataFrame
    frequency: Frequency = Frequency.DAY_1
    asset_class: AssetClass = AssetClass.EQUITY
    currency: str = "USD"
    price_basis: PriceBasis = PriceBasis.UNKNOWN
    origin: Origin = Origin.USER
    close_only: bool = False
    has_volume: bool = True
    ppy: float | None = None
    meta: dict[str, object] = field(default_factory=dict)

    @property
    def periods_per_year(self) -> float:
        return self.ppy or periods_per_year(self.frequency, self.asset_class)

    @property
    def index(self) -> pd.DatetimeIndex:
        return pd.DatetimeIndex(self.frame.index)

    @property
    def close(self) -> pd.Series:
        return self.frame["close"]

    def __len__(self) -> int:
        return len(self.frame)

    def slice(self, start: str | pd.Timestamp | None, end: str | pd.Timestamp | None) -> Self:
        """Rows with start <= label <= end. A date without a time includes the whole end day."""
        lo, hi = to_utc(start), to_utc(end, end_of_day=True)
        mask = np.ones(len(self.frame), dtype=bool)
        if lo is not None:
            mask &= np.asarray(self.index >= lo)
        if hi is not None:
            mask &= np.asarray(self.index <= hi)
        return replace(self, frame=self.frame.loc[mask])

    def head(self, n: int) -> Self:
        return replace(self, frame=self.frame.iloc[:n])

    def with_frame(self, frame: pd.DataFrame) -> Self:
        return replace(self, frame=frame)

    def adjusted(self) -> Self:
        """Scale OHLC by adj_close / close so that returns include splits and dividends.

        Volume is left untouched: the factor mixes splits (which rescale volume) and dividends
        (which do not), and it cannot be separated from these two columns alone.
        """
        if "adj_close" not in self.frame or self.frame["adj_close"].isna().all():
            raise DataError(f"{self.symbol}: there is no adj_close column to adjust with")
        f = self.frame.copy()
        factor = f["adj_close"] / f["close"]
        for col in ("open", "high", "low", "close"):
            f[col] = f[col] * factor
        return replace(self, frame=f, price_basis=PriceBasis.TOTAL_RETURN)


def to_utc(value: str | pd.Timestamp | None, *, end_of_day: bool = False) -> pd.Timestamp | None:
    if value is None or value == "":
        return None
    ts = pd.Timestamp(value)
    date_only = isinstance(value, str) and len(value.strip()) <= 10
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    if end_of_day and date_only:
        ts = ts + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    return ts
