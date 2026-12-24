"""Strategy contract.

A strategy maps bars to a target position. The value at bar t is the position the strategy wants
after seeing bar t close; when and at what price that position is obtained is the engine's business.

Targets are in [-1, 1]: 1 is fully long, -1 fully short, 0 flat. NaN means "no opinion", and the
engine keeps whatever position it has.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from qrp.core.types import Bars
from qrp.indicators.registry import Param


@dataclass(frozen=True)
class Strategy:
    id: str
    name: str
    category: str  # reference | trend | mean_reversion | momentum | breakout
    description: str
    hypothesis: str
    rules: list[str]
    risks: list[str]
    limitations: list[str]
    generate: Callable[[Bars, dict[str, Any]], pd.Series]
    warmup: Callable[[dict[str, Any]], int]
    params: list[Param] = field(default_factory=list)
    check: Callable[[dict[str, Any]], str | None] = lambda _: None  # returns an error message


def hold_between(entry: pd.Series, exit_: pd.Series, defined: pd.Series | None = None) -> pd.Series:
    """1 from the bar where `entry` is true until the bar where `exit_` is true, else 0.

    If both are true on the same bar the exit wins. Bars where `defined` is false are NaN until the
    first defined bar and carry the current state afterwards.
    """
    e = entry.fillna(False).to_numpy(dtype=bool)
    x = exit_.fillna(False).to_numpy(dtype=bool)
    ok = np.ones(len(e), dtype=bool) if defined is None else defined.to_numpy(dtype=bool)
    out = np.full(len(e), np.nan)
    state = 0.0
    started = False
    for i in range(len(e)):
        if not started:
            if not ok[i]:
                continue
            started = True
        if state and x[i]:
            state = 0.0
        elif not state and e[i] and not x[i]:
            state = 1.0
        out[i] = state
    return pd.Series(out, index=entry.index)


def crosses_above(a: pd.Series, b: pd.Series) -> pd.Series:
    """a is above b now and was not on the previous bar."""
    prev_a, prev_b = a.shift(1), b.shift(1)
    return (a > b) & (prev_a <= prev_b)


def crosses_below(a: pd.Series, b: pd.Series) -> pd.Series:
    prev_a, prev_b = a.shift(1), b.shift(1)
    return (a < b) & (prev_a >= prev_b)
