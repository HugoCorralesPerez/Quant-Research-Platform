"""US Energy Information Administration daily spot prices."""

from __future__ import annotations

import numpy as np
import pandas as pd
import xlrd

from qrp.core.errors import DataError
from qrp.core.types import AssetClass, Bars, Frequency, Origin, PriceBasis
from qrp.data.sources.base import FetchedDataset, SourceInfo, http_get

SERIES = {
    "WTI": (
        "WTI crude oil, Cushing, spot (USD per barrel)",
        "https://www.eia.gov/dnav/pet/hist_xls/RWTCd.xls",
    ),
    "BRENT": (
        "Brent crude oil, Europe, spot (USD per barrel)",
        "https://www.eia.gov/dnav/pet/hist_xls/RBRTEd.xls",
    ),
    "HENRYHUB": (
        "Henry Hub natural gas, spot (USD per million Btu)",
        "https://www.eia.gov/dnav/ng/hist_xls/RNGWHHDd.xls",
    ),
}

INFO = SourceInfo(
    id="eia",
    name="US Energy Information Administration — spot prices",
    url="https://www.eia.gov/dnav/pet/pet_pri_spt_s1_d.htm",
    license="US government work, public domain; acknowledgement requested",
    attribution="Source: U.S. Energy Information Administration",
    redistributable=True,
    frequencies=["1d"],
    limitations=[
        "One spot price per day; there is no open, high, low or volume.",
        "Physical spot prices cannot be held as an investment: storage, financing and roll costs are not included.",
        "The published history has many missing sessions before 2008, well beyond holidays.",
        "WTI settled at −36.98 USD on 2020-04-20, so percentage returns are undefined around that date.",
    ],
)


def parse_xls(content: bytes) -> pd.Series:
    try:
        book = xlrd.open_workbook(file_contents=content)
    except xlrd.XLRDError as exc:
        raise DataError(f"the EIA workbook cannot be read: {exc}") from exc
    sheet = book.sheet_by_name("Data 1")
    rows = [
        (xlrd.xldate_as_datetime(sheet.cell_value(r, 0), book.datemode), sheet.cell_value(r, 1))
        for r in range(3, sheet.nrows)
        if sheet.cell_type(r, 1) == xlrd.XL_CELL_NUMBER
    ]
    index = pd.DatetimeIndex([r[0] for r in rows], tz="UTC", name="timestamp").as_unit("ns")
    return pd.Series([float(r[1]) for r in rows], index=index).sort_index()


def dataset(symbol: str, series: pd.Series) -> FetchedDataset:
    series = series.dropna()
    frame = pd.DataFrame(dict.fromkeys(("open", "high", "low", "close"), series))
    frame["volume"] = np.nan
    bars = Bars(
        symbol=symbol,
        frame=frame,
        frequency=Frequency.DAY_1,
        asset_class=AssetClass.COMMODITY,
        currency="USD",
        price_basis=PriceBasis.NOT_APPLICABLE,
        origin=Origin.REAL,
        close_only=True,
        has_volume=False,
    )
    return FetchedDataset(
        bars, SERIES[symbol][0], INFO, "America/New_York", limitations=list(INFO.limitations)
    )


def download(symbol: str) -> FetchedDataset:
    if symbol not in SERIES:
        raise DataError(f"unknown EIA series {symbol!r}; available: {', '.join(SERIES)}")
    return dataset(symbol, parse_xls(http_get(SERIES[symbol][1]).content))
