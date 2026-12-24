"""Datasets, sources, imports and price charts."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from qrp.core.errors import ConfigError, DataError
from qrp.core.types import AssetClass, Bars, Frequency, PriceBasis, to_utc
from qrp.data.importers import RawImport, normalise, read_csv, read_parquet
from qrp.data.quality import assess
from qrp.data.resample import resample
from qrp.data.sources import bitstamp, ecb, eia, synthetic
from qrp.indicators.registry import INDICATORS, compute
from qrp.services import Services, get_services

router = APIRouter(tags=["data"])
S = Annotated[Services, Depends(get_services)]
SOURCES = {m.INFO.id: m for m in (ecb, eia, bitstamp, synthetic)}


@router.get("/datasets")
def list_datasets(s: S) -> list[dict[str, Any]]:
    return s.catalog.list_datasets()


@router.get("/datasets/{version_id}")
def describe_dataset(version_id: int, s: S) -> dict[str, Any]:
    return s.catalog.describe(version_id)


@router.delete("/datasets/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: int, s: S) -> None:
    s.catalog.delete_dataset(dataset_id)


@router.get("/sources")
def list_sources(s: S) -> list[dict[str, Any]]:
    symbols = {"ecb": [*_ecb_symbols()], "eia": [*eia.SERIES], "bitstamp": [*bitstamp.PAIRS]}
    return [
        {
            **asdict(m.INFO),
            "symbols": symbols.get(k, []),
            "network_enabled": s.settings.network_enabled,
        }
        for k, m in SOURCES.items()
    ]


def _ecb_symbols() -> dict[str, tuple[str, bool]]:
    out = {f"EUR{c}": (c, False) for c in ("USD", "JPY", "GBP", "CHF")}
    out |= {f"{c}EUR": (c, True) for c in ("USD", "JPY", "GBP", "CHF", "AUD", "CAD", "NOK", "SEK")}
    return out


class FetchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    symbol: str
    frequency: Frequency = Frequency.DAY_1
    start: str = "2015-01-01"
    end: str | None = None


@router.post("/sources/fetch")
def fetch_source(body: FetchRequest, s: S) -> dict[str, Any]:
    """Download from a free public source. This is the only part of the platform that uses the network."""
    if body.source == "ecb":
        pairs = _ecb_symbols()
        if body.symbol not in pairs:
            raise ConfigError(f"unknown ECB pair {body.symbol!r}")
        currency, inverse = pairs[body.symbol]
        item = ecb.pair(ecb.download(), currency, inverse=inverse)
    elif body.source == "eia":
        item = eia.download(body.symbol)
    elif body.source == "bitstamp":
        item = bitstamp.download(body.symbol, body.frequency, body.start, body.end)
    else:
        raise ConfigError(f"{body.source!r} cannot be downloaded")
    version_id, created = s.catalog.register(item)
    return {"created": created, "dataset": s.catalog.describe(version_id)}


# -- imports -----------------------------------------------------------------------------------------


async def _read(file: UploadFile, s: Services) -> bytes:
    limit = s.settings.max_upload_mb * 1024 * 1024
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise DataError(f"the file is larger than {s.settings.max_upload_mb} MB")
    return content


def _parse(
    name: str,
    content: bytes,
    columns: dict[str, str],
    date_format: str | None,
    timezone: str,
    decimal: str,
) -> RawImport:
    if name.lower().endswith((".parquet", ".pq")):
        return read_parquet(content, columns=columns or None, timezone=timezone)
    return read_csv(
        content,
        columns=columns or None,
        date_format=date_format or None,
        timezone=timezone,
        decimal=decimal,
    )


def _columns(**given: str) -> dict[str, str]:
    return {k: v for k, v in given.items() if v}


@router.post("/datasets/preview")
async def preview_import(
    s: S,
    file: Annotated[UploadFile, File()],
    date_format: Annotated[str, Form()] = "",
    timezone: Annotated[str, Form()] = "UTC",
    decimal: Annotated[str, Form()] = ".",
) -> dict[str, Any]:
    """Show how a file would be read, without storing anything."""
    raw = _parse(file.filename or "", await _read(file, s), {}, date_format, timezone, decimal)
    frame, repairs = normalise(raw.frame)
    if frame.empty:
        raise DataError("no usable rows were found")
    gaps = frame.index.to_series().diff().dropna().median()
    head = frame.head(8)
    return {
        "mapping": raw.mapping,
        "rows": len(raw.frame),
        "usable_rows": len(frame),
        "start": frame.index[0].isoformat(),
        "end": frame.index[-1].isoformat(),
        "close_only": raw.close_only,
        "has_volume": raw.has_volume,
        "bad_timestamps": raw.bad_timestamps,
        "bad_numbers": raw.bad_numbers,
        "currencies": raw.currencies,
        "repairs": repairs.as_dict(),
        "median_gap_hours": gaps.total_seconds() / 3600 if len(frame) > 1 else None,
        "columns": list(head.columns),
        "sample": [
            [i.isoformat(), *[None if v != v else v for v in row]]
            for i, row in zip(head.index, head.to_numpy(dtype=float).tolist(), strict=True)
        ],
    }


@router.post("/datasets/import")
async def import_dataset(
    s: S,
    file: Annotated[UploadFile, File()],
    symbol: Annotated[str, Form()],
    frequency: Annotated[Frequency, Form()],
    asset_class: Annotated[AssetClass, Form()],
    currency: Annotated[str, Form(min_length=3, max_length=5)],
    price_basis: Annotated[PriceBasis, Form()] = PriceBasis.UNKNOWN,
    name: Annotated[str, Form(max_length=120)] = "",
    source_note: Annotated[str, Form(max_length=500)] = "",
    date_format: Annotated[str, Form()] = "",
    timezone: Annotated[str, Form()] = "UTC",
    decimal: Annotated[str, Form()] = ".",
) -> dict[str, Any]:
    raw = _parse(file.filename or "", await _read(file, s), {}, date_format, timezone, decimal)
    version_id, _, created = s.catalog.import_raw(
        raw,
        symbol=symbol,
        name=name,
        frequency=frequency,
        asset_class=asset_class,
        currency=currency,
        price_basis=price_basis,
        timezone=timezone,
        source_note=source_note,
    )
    return {"created": created, "dataset": s.catalog.describe(version_id)}


# -- charts ------------------------------------------------------------------------------------------


class IndicatorRequest(BaseModel):
    id: str
    params: dict[str, float] = Field(default_factory=dict)


class ChartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str | None = None
    end: str | None = None
    frequency: Frequency | None = None
    indicators: list[IndicatorRequest] = Field(default_factory=list, max_length=8)
    max_bars: int = Field(4000, ge=100, le=20_000)


def _numbers(values: pd.Series) -> list[float | None]:
    return [None if not np.isfinite(v) else float(v) for v in values.to_numpy(dtype=float)]


def _merge(bars: Bars, size: int) -> pd.DataFrame:
    """Join `size` consecutive bars into one so that a chart stays readable, keeping every extreme."""
    groups = np.arange(len(bars)) // size
    rules = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    out = bars.frame[list(rules)].groupby(groups).agg(rules)
    out.index = bars.index[np.minimum(np.arange(size - 1, size * len(out), size), len(bars) - 1)]
    return out


@router.post("/datasets/{version_id}/chart")
def chart(version_id: int, body: ChartRequest, s: S) -> dict[str, Any]:
    bars = s.catalog.load(version_id)
    if body.frequency and body.frequency != bars.frequency:
        bars = resample(bars, body.frequency)
    # Indicators see the bars before the visible range, so their first visible values are complete.
    computed = [(r, compute(bars, r.id, r.params)) for r in body.indicators]
    lo, hi = to_utc(body.start), to_utc(body.end)
    visible = bars.slice(body.start, body.end)
    if len(visible) == 0:
        raise DataError("there are no bars in this period")
    size = -(-len(visible) // body.max_bars)
    frame = _merge(visible, size) if size > 1 else visible.frame
    index = pd.DatetimeIndex(frame.index)
    report = assess(visible)
    return {
        "symbol": bars.symbol,
        "currency": bars.currency,
        "frequency": bars.frequency.value,
        "origin": bars.origin.value,
        "close_only": bars.close_only,
        "merged_bars": size,
        "bars": len(visible),
        "time": [t.isoformat() for t in index],
        **{c: _numbers(frame[c]) for c in ("open", "high", "low", "close", "volume")},
        "indicators": [
            {
                "id": r.id,
                "name": INDICATORS[r.id].name,
                "params": r.params,
                "overlay": INDICATORS[r.id].overlay,
                "outputs": [{"name": c, "values": _numbers(f[c].reindex(index))} for c in f],
            }
            for r, f in computed
        ],
        "quality": {
            "status": report.status,
            "issues": [vars(i) for i in report.issues],
            "checks_run": report.checks_run,
        },
        "period": {
            "start": lo.isoformat() if lo is not None else None,
            "end": hi.isoformat() if hi is not None else None,
        },
    }
