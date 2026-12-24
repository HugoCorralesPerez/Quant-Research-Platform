"""ECB euro foreign exchange reference rates."""

from __future__ import annotations

import io
import zipfile

import numpy as np
import pandas as pd

from qrp.core.errors import DataError
from qrp.core.types import AssetClass, Bars, Frequency, Origin, PriceBasis
from qrp.data.sources.base import FetchedDataset, SourceInfo, http_get

URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"

INFO = SourceInfo(
    id="ecb",
    name="European Central Bank — euro reference rates",
    url="https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/",
    license="Free use if reproduced accurately, the ECB is cited and modifications are stated",
    attribution="Source: European Central Bank",
    redistributable=True,
    frequencies=["1d"],
    limitations=[
        "One reference rate per TARGET business day; there is no open, high, low or volume.",
        "Rates come from a concertation around 14:15 CET and are published for information. They are not executable quotes.",
        "Spot rates exclude the interest-rate differential, so they do not show the return of holding a currency.",
    ],
)


def parse_wide(content: bytes) -> pd.DataFrame:
    """Dates by currency, in units of currency per euro."""
    if content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            content = archive.read(archive.namelist()[0])
    wide = pd.read_csv(io.BytesIO(content), na_values=["N/A"], index_col=0)
    wide = wide.loc[:, [c for c in wide.columns if len(str(c).strip()) == 3]]
    wide.columns = [str(c).strip() for c in wide.columns]
    wide.index = pd.to_datetime(wide.index, format="%Y-%m-%d", utc=True).as_unit("ns")
    wide.index.name = "timestamp"
    return wide.sort_index().astype("float64")


def download() -> pd.DataFrame:
    return parse_wide(http_get(URL).content)


def pair(wide: pd.DataFrame, currency: str, *, inverse: bool = False) -> FetchedDataset:
    """EURXXX as published, or XXXEUR (the price of one unit of currency in euro) when inverse."""
    if currency not in wide:
        raise DataError(f"the ECB does not publish {currency}")
    series = wide[currency].dropna()
    transformation = None
    if inverse:
        series = 1.0 / series
        transformation = (
            f"Computed by QRP as 1 / EUR{currency}; the ECB publishes only EUR{currency}."
        )
    frame = pd.DataFrame(dict.fromkeys(("open", "high", "low", "close"), series))
    frame["volume"] = np.nan
    symbol = f"{currency}EUR" if inverse else f"EUR{currency}"
    bars = Bars(
        symbol=symbol,
        frame=frame,
        frequency=Frequency.DAY_1,
        asset_class=AssetClass.FX,
        currency="EUR" if inverse else currency,
        price_basis=PriceBasis.NOT_APPLICABLE,
        origin=Origin.REAL,
        close_only=True,
        has_volume=False,
        ppy=256.0,
    )
    name = f"{currency} priced in euro" if inverse else f"Euro priced in {currency}"
    return FetchedDataset(
        bars,
        name,
        INFO,
        "Europe/Berlin",
        limitations=list(INFO.limitations),
        transformation=transformation,
    )
