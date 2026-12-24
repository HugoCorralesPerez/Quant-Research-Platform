"""Read CSV and Parquet files into the canonical schema.

Import happens in two steps so that nothing is repaired silently. `read_*` returns the rows as they
are in the file; `normalise` sorts and deduplicates them and reports every change it makes.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from qrp.core.errors import DataError
from qrp.core.types import OHLCV

_ALIASES: dict[str, tuple[str, ...]] = {
    "timestamp": (
        "timestamp",
        "date",
        "datetime",
        "time",
        "fecha",
        "observation_date",
        "open_time",
    ),
    "open": ("open", "o", "apertura", "price_open"),
    "high": ("high", "h", "max", "maximo", "price_high"),
    "low": ("low", "l", "min", "minimo", "price_low"),
    "close": ("close", "c", "last", "price", "cierre", "value", "price_close"),
    "volume": ("volume", "vol", "v", "volumen"),
    "adj_close": ("adj_close", "adj close", "adjclose", "adjusted_close", "adjusted close"),
    "currency": ("currency", "divisa", "ccy"),
}


@dataclass
class RawImport:
    """Rows as found in the file, plus what was learned while parsing them."""

    frame: pd.DataFrame  # column "timestamp" plus canonical columns; order and duplicates preserved
    close_only: bool
    has_volume: bool
    bad_timestamps: int = 0
    bad_numbers: dict[str, int] = field(default_factory=dict)
    currencies: list[str] = field(default_factory=list)
    mapping: dict[str, str] = field(default_factory=dict)


def _resolve_columns(columns: list[str], overrides: dict[str, str] | None) -> dict[str, str]:
    lowered = {str(c).strip().lower(): c for c in columns}
    mapping: dict[str, str] = {}
    for target, names in _ALIASES.items():
        if overrides and overrides.get(target):
            if overrides[target] not in columns:
                raise DataError(f"column {overrides[target]!r} is not in the file")
            mapping[target] = overrides[target]
            continue
        for name in names:
            if name in lowered:
                mapping[target] = lowered[name]
                break
    if "timestamp" not in mapping:
        raise DataError(f"no date column found; the file has {columns}")
    if "close" not in mapping:
        raise DataError(f"no close or price column found; the file has {columns}")
    return mapping


def parse_timestamps(
    values: pd.Series, date_format: str | None = None, timezone: str = "UTC"
) -> pd.Series:
    """Parse to UTC. Raises when day/month order is ambiguous instead of guessing."""
    if isinstance(values.dtype, pd.DatetimeTZDtype):
        return values.dt.tz_convert("UTC")
    if pd.api.types.is_datetime64_any_dtype(values):
        parsed = values
    elif pd.api.types.is_numeric_dtype(values):
        finite = values.dropna()
        if finite.empty:
            raise DataError("the date column is empty")
        top = float(finite.abs().max())
        unit = "s" if top < 1e11 else "ms" if top < 1e14 else "us" if top < 1e17 else "ns"
        return pd.to_datetime(values, unit=unit, errors="coerce", utc=True)
    else:
        text = values.astype("string").str.strip()
        if date_format:
            parsed = pd.to_datetime(text, format=date_format, errors="coerce")
        else:
            sample = text.dropna()
            if sample.empty:
                raise DataError("the date column is empty")
            slashed = sample.str.extract(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}").dropna()
            if len(slashed) > len(sample) / 2:
                first, second = slashed[0].astype(int), slashed[1].astype(int)
                day_first = bool((first > 12).any())
                month_first = bool((second > 12).any())
                if day_first == month_first:
                    raise DataError(
                        "dates like 03/04/2020 are ambiguous in this file; "
                        "pass an explicit date format such as %d/%m/%Y"
                    )
                parsed = pd.to_datetime(  # type: ignore[call-overload]
                    text, dayfirst=day_first, format="mixed", errors="coerce", utc=False
                )
            else:
                parsed = pd.to_datetime(text, format="ISO8601", errors="coerce", utc=False)
        if parsed.dtype == object:  # mixed offsets
            parsed = pd.to_datetime(text, format="ISO8601", errors="coerce", utc=True)
    if getattr(parsed.dt, "tz", None) is not None:
        return parsed.dt.tz_convert("UTC")
    # A pure date is a session label and stays at midnight UTC whatever the exchange time zone is.
    if (parsed.dropna() == parsed.dropna().dt.normalize()).all():
        return parsed.dt.tz_localize("UTC")
    return parsed.dt.tz_localize(timezone, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")


def _to_canonical(
    raw: pd.DataFrame,
    mapping_overrides: dict[str, str] | None,
    date_format: str | None,
    timezone: str,
    decimal: str = ".",
) -> RawImport:
    if raw.empty:
        raise DataError("the file has no rows")
    mapping = _resolve_columns(list(raw.columns), mapping_overrides)
    out = pd.DataFrame(
        {"timestamp": parse_timestamps(raw[mapping["timestamp"]], date_format, timezone)}
    )
    bad_numbers: dict[str, int] = {}
    for col in ("open", "high", "low", "close", "volume", "adj_close"):
        if col not in mapping:
            continue
        source = raw[mapping[col]]
        if not pd.api.types.is_numeric_dtype(source):
            text = source.astype("string").str.strip()
            if decimal == ",":
                text = text.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
            blank = text.isna() | text.str.fullmatch(r"(?i)|n/?a|nan|null|-|\.")
            numeric = pd.to_numeric(text.mask(blank), errors="coerce")
            wrong = int((numeric.isna() & ~blank.fillna(True)).sum())
            if wrong:
                bad_numbers[col] = wrong
            source = numeric
        out[col] = source.to_numpy(dtype="float64", na_value=np.nan)
    close_only = not {"open", "high", "low"} <= set(out.columns)
    if close_only:
        for col in ("open", "high", "low"):
            out[col] = out["close"]
    has_volume = "volume" in out.columns and bool(out["volume"].notna().any())
    if "volume" not in out.columns:
        out["volume"] = np.nan
    currencies: list[str] = []
    if "currency" in mapping:
        currencies = sorted({str(c).strip().upper() for c in raw[mapping["currency"]].dropna()})
    bad_ts = int(out["timestamp"].isna().sum())
    if bad_ts == len(out):
        raise DataError("no date could be parsed; pass an explicit date format")
    order = ["timestamp", *OHLCV, *(["adj_close"] if "adj_close" in out else [])]
    return RawImport(out[order], close_only, has_volume, bad_ts, bad_numbers, currencies, mapping)


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("latin-1")


def _sniff(text: str) -> str:
    try:
        return csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def read_csv(
    content: bytes | str,
    *,
    columns: dict[str, str] | None = None,
    date_format: str | None = None,
    timezone: str = "UTC",
    delimiter: str | None = None,
    decimal: str = ".",
) -> RawImport:
    text = _decode(content) if isinstance(content, bytes) else content
    if not text.strip():
        raise DataError("the file is empty")
    try:
        # Everything is read as text: number parsing is ours so that failures can be counted.
        raw = pd.read_csv(
            io.StringIO(text),
            sep=delimiter or _sniff(text),
            dtype="string",
            keep_default_na=False,
            skipinitialspace=True,
        )
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise DataError(f"the CSV cannot be parsed: {exc}") from exc
    raw.columns = [str(c).strip() for c in raw.columns]
    raw = raw.loc[:, [c for c in raw.columns if not re.fullmatch(r"Unnamed.*|", c)]]
    mapping = _resolve_columns(list(raw.columns), columns)
    ts = raw[mapping["timestamp"]]
    digits = pd.to_numeric(ts, errors="coerce")
    if digits.notna().mean() > 0.99 and float(digits.abs().max()) > 1e8 and not date_format:
        raw[mapping["timestamp"]] = digits  # epoch seconds or finer
    return _to_canonical(raw, columns, date_format, timezone, decimal)


def read_parquet(
    content: bytes, *, columns: dict[str, str] | None = None, timezone: str = "UTC"
) -> RawImport:
    try:
        raw = pd.read_parquet(io.BytesIO(content))
    except Exception as exc:
        raise DataError(f"the Parquet file cannot be read: {exc}") from exc
    if isinstance(raw.index, pd.DatetimeIndex):
        raw = raw.rename_axis("timestamp").reset_index()
    return _to_canonical(raw, columns, None, timezone)


@dataclass
class Repairs:
    """What `normalise` changed."""

    dropped_bad_timestamps: int = 0
    dropped_empty_rows: int = 0
    exact_duplicates: int = 0
    conflicting_duplicates: int = 0
    reordered: bool = False

    def as_dict(self) -> dict[str, int | bool]:
        return dict(self.__dict__)


def normalise(raw: pd.DataFrame) -> tuple[pd.DataFrame, Repairs]:
    """Sort by time and remove duplicated timestamps. Prices are never modified or filled.

    When two rows share a timestamp but disagree, the last one in file order is kept and counted as
    a conflict, which the quality report treats as critical.
    """
    repairs = Repairs()
    frame = raw.copy()
    bad = frame["timestamp"].isna()
    repairs.dropped_bad_timestamps = int(bad.sum())
    frame = frame.loc[~bad]
    prices = [c for c in frame.columns if c != "timestamp"]
    empty = frame[["open", "high", "low", "close"]].isna().all(axis=1)
    repairs.dropped_empty_rows = int(empty.sum())
    frame = frame.loc[~empty]
    if frame.empty:
        raise DataError("no usable rows remain after parsing")
    exact = frame.duplicated(subset=["timestamp", *prices], keep="last")
    repairs.exact_duplicates = int(exact.sum())
    frame = frame.loc[~exact]
    conflict = frame.duplicated(subset=["timestamp"], keep="last")
    repairs.conflicting_duplicates = int(conflict.sum())
    frame = frame.loc[~conflict]
    repairs.reordered = not frame["timestamp"].is_monotonic_increasing
    frame = frame.sort_values("timestamp").set_index("timestamp")
    frame.index = pd.DatetimeIndex(frame.index).as_unit("ns")
    return frame.astype("float64"), repairs
