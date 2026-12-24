"""Aggregate bars to a lower frequency without creating partial or mislabelled bars."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd

from qrp.core.errors import ConfigError
from qrp.core.types import Bars, Frequency, periods_per_year

_RULES = {
    Frequency.MIN_5: "5min",
    Frequency.MIN_15: "15min",
    Frequency.HOUR_1: "1h",
    Frequency.HOUR_4: "4h",
}


def resample(bars: Bars, target: Frequency) -> Bars:
    """Return bars at `target` frequency.

    Daily and slower bars are labelled with the last session they contain, which is the first date
    on which the bar is fully known. An unfinished last week or month is dropped.
    """
    if target is bars.frequency:
        return bars
    if target.minutes < bars.frequency.minutes:
        raise ConfigError(f"cannot upsample {bars.frequency.value} bars to {target.value}")
    f = bars.frame
    how: dict[str, str] = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "adj_close" in f:
        how["adj_close"] = "last"
    idx = bars.index
    if target.is_intraday:
        key = pd.Series(idx.floor(_RULES[target]), index=f.index)
    elif target is Frequency.DAY_1:
        key = pd.Series(idx.normalize(), index=f.index)
    else:
        naive = idx.tz_localize(None)
        periods = naive.to_period("W-SUN" if target is Frequency.WEEK_1 else "M")
        key = pd.Series(periods.start_time.tz_localize("UTC"), index=f.index)
    grouped = f.groupby(key.to_numpy())
    out = grouped.agg(how)
    out["volume"] = grouped["volume"].sum(min_count=1)
    if target in {Frequency.WEEK_1, Frequency.MONTH_1}:
        last_label = pd.Series(idx, index=f.index).groupby(key.to_numpy()).last()
        naive_last = idx[-1].tz_localize(None)
        if target is Frequency.WEEK_1:
            final_session = naive_last.to_period("W-SUN").end_time.normalize() - pd.Timedelta(
                days=2
            )
        else:
            final_session = (naive_last + pd.offsets.BMonthEnd(0)).normalize()
        out.index = pd.DatetimeIndex(last_label)
        if naive_last.normalize() < final_session:
            out = out.iloc[:-1]
    out.index = pd.DatetimeIndex(out.index)
    if out.index.tz is None:
        out.index = out.index.tz_localize("UTC")
    out.index = out.index.as_unit("ns")
    out.index.name = "timestamp"
    out = out[list(f.columns)]
    # The aggregate of a close-only series does have a real high and low of closes, but not of trades.
    return replace(
        bars, frame=out, frequency=target, ppy=periods_per_year(target, bars.asset_class)
    )
