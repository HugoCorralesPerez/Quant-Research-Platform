"""Bitstamp public OHLC endpoint. Data stays on the user's machine and is never committed."""

from __future__ import annotations

import pandas as pd

from qrp.core.errors import DataError
from qrp.core.types import AssetClass, Bars, Frequency, Origin, PriceBasis
from qrp.data.sources.base import FetchedDataset, SourceInfo, http_get

BASE = "https://www.bitstamp.net/api/v2/ohlc/{pair}/"
PAIRS = {"BTCUSD": "btcusd", "ETHUSD": "ethusd", "LTCUSD": "ltcusd", "XRPUSD": "xrpusd"}
_STEP = {Frequency.HOUR_1: 3600, Frequency.HOUR_4: 14400, Frequency.DAY_1: 86400}

INFO = SourceInfo(
    id="bitstamp",
    name="Bitstamp public API",
    url="https://www.bitstamp.net/api/",
    license="Exchange API terms; redistribution not verified, so files stay local",
    attribution="Source: Bitstamp",
    redistributable=False,
    frequencies=["1h", "4h", "1d"],
    limitations=[
        "Prices and volume come from one exchange and may differ from the wider market.",
        "Liquidity before 2013 was thin; early bars can be flat or missing.",
    ],
)


def download(
    symbol: str, frequency: Frequency, start: str, end: str | None = None
) -> FetchedDataset:
    if symbol not in PAIRS:
        raise DataError(f"unknown Bitstamp pair {symbol!r}; available: {', '.join(PAIRS)}")
    if frequency not in _STEP:
        raise DataError(f"Bitstamp is available at {', '.join(f.value for f in _STEP)}")
    step = _STEP[frequency]
    now = pd.Timestamp.now(tz="UTC")
    cursor = int(pd.Timestamp(start, tz="UTC").timestamp())
    stop = int((pd.Timestamp(end, tz="UTC") if end else now).timestamp())
    rows: list[dict[str, str]] = []
    for _ in range(200):  # at most 200,000 bars
        payload = http_get(
            BASE.format(pair=PAIRS[symbol]), {"step": step, "limit": 1000, "start": cursor}
        ).json()
        batch = payload.get("data", {}).get("ohlc", [])
        rows.extend(b for b in batch if int(b["timestamp"]) <= stop)
        if not batch or int(batch[-1]["timestamp"]) >= stop or len(batch) < 1000:
            break
        cursor = int(batch[-1]["timestamp"]) + step
    if not rows:
        raise DataError("Bitstamp returned no bars for that period")
    raw = pd.DataFrame(rows).drop_duplicates("timestamp", keep="last")
    index = pd.to_datetime(raw["timestamp"].astype("int64"), unit="s", utc=True)
    frame = raw[["open", "high", "low", "close", "volume"]].astype("float64")
    frame.index = pd.DatetimeIndex(index, name="timestamp").as_unit("ns")
    frame = frame.sort_index()
    # The bar in progress has a provisional close; keeping it would leak an unfinished price.
    frame = frame.loc[pd.DatetimeIndex(frame.index) <= now - pd.Timedelta(seconds=step)]
    bars = Bars(
        symbol=symbol,
        frame=frame,
        frequency=frequency,
        asset_class=AssetClass.CRYPTO,
        currency="USD",
        price_basis=PriceBasis.NOT_APPLICABLE,
        origin=Origin.REAL,
    )
    return FetchedDataset(
        bars,
        f"{symbol[:3]} in US dollars, Bitstamp",
        INFO,
        "UTC",
        limitations=list(INFO.limitations),
    )
