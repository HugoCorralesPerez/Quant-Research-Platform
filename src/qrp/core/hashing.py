"""Deterministic fingerprints for data, configurations and results."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd


def frame_hash(frame: pd.DataFrame) -> str:
    """SHA-256 of a time-indexed frame.

    The digest covers column names, timestamps in nanoseconds and IEEE-754 values, so it does not
    depend on the file format, the compression or the library that wrote the file.
    """
    h = hashlib.sha256()
    index = pd.DatetimeIndex(frame.index).as_unit("ns")
    h.update(index.asi8.astype("<i8").tobytes())
    for col in sorted(frame.columns):
        values = frame[col].to_numpy(dtype="<f8", na_value=np.nan).copy()
        values[np.isnan(values)] = np.nan  # one canonical NaN payload
        values[values == 0.0] = 0.0  # -0.0 and 0.0 are the same price
        h.update(col.encode())
        h.update(values.tobytes())
    return h.hexdigest()


def _default(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    raise TypeError(f"cannot serialise {type(obj)!r}")


def config_hash(config: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON form of a configuration."""
    payload = json.dumps(config, sort_keys=True, separators=(",", ":"), default=_default)
    return hashlib.sha256(payload.encode()).hexdigest()


def array_hash(values: np.ndarray, decimals: int = 8) -> str:
    """Hash of values rounded to `decimals`, to compare results across machines."""
    rounded = np.round(np.asarray(values, dtype="<f8"), decimals) + 0.0
    return hashlib.sha256(rounded.tobytes()).hexdigest()
