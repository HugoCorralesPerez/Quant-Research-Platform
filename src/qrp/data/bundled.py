"""Datasets shipped with the repository, and the script that refreshes them."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from qrp.config import get_settings
from qrp.data.catalog import Catalog
from qrp.data.sources import ecb, eia, synthetic
from qrp.data.sources.base import FetchedDataset

ECB_DIRECT = ["USD", "JPY", "GBP", "CHF"]
ECB_IN_EURO = ["USD", "JPY", "GBP", "CHF", "AUD", "CAD", "NOK", "SEK"]


def _manifest(directory: Path) -> dict[str, dict[str, str]]:
    return json.loads((directory / "manifest.json").read_text())


def load_bundled(directory: Path | None = None) -> list[FetchedDataset]:
    directory = directory or get_settings().bundled_dir
    manifest = _manifest(directory)
    out: list[FetchedDataset] = []
    wide = ecb.parse_wide((directory / "ecb_reference_rates.csv").read_bytes())
    ecb_date = datetime.fromisoformat(manifest["ecb_reference_rates.csv"]["downloaded_at"])
    for ccy in ECB_DIRECT:
        out.append(ecb.pair(wide, ccy))
    for ccy in ECB_IN_EURO:
        out.append(ecb.pair(wide, ccy, inverse=True))
    for item in out:
        item.downloaded_at = ecb_date
    energy = pd.read_csv(directory / "eia_energy_spot.csv", index_col=0)
    energy.index = pd.to_datetime(energy.index, format="%Y-%m-%d", utc=True).as_unit("ns")
    energy.index.name = "timestamp"
    eia_date = datetime.fromisoformat(manifest["eia_energy_spot.csv"]["downloaded_at"])
    for symbol in eia.SERIES:
        item = eia.dataset(symbol, energy[symbol])
        item.downloaded_at = eia_date
        out.append(item)
    synthetic_date = datetime.fromisoformat("2026-12-24T00:00:00+00:00")
    for item in synthetic.generate():
        item.downloaded_at = synthetic_date
        out.append(item)
    return out


def seed(catalog: Catalog) -> int:
    """Register the bundled datasets. Safe to call repeatedly. Returns how many were new."""
    return sum(catalog.register(item)[1] for item in load_bundled())
