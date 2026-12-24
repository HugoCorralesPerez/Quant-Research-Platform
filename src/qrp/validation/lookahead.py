"""Detect strategies that use information from the future.

The audit relies on one property: a causal signal at bar t cannot change when bars after t are
removed or altered. It is checked by running the strategy on truncated histories and on histories
whose future was replaced. Passing is strong evidence, not proof: a leak that only shows up at
untested dates would go unnoticed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from qrp.core.errors import ConfigError, LookAheadError
from qrp.core.types import Bars
from qrp.strategies.registry import StrategyRef, generate_targets, strategy_warmup


@dataclass
class LookAheadReport:
    passed: bool
    checks: int
    cuts: list[str]
    violation: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _cut_points(n: int, warmup: int, count: int, seed: int) -> list[int]:
    lo = min(max(warmup + 5, 20), n - 2)
    if n - 1 <= lo:
        raise ConfigError("there is not enough history to audit this strategy")
    rng = np.random.default_rng(seed)
    points = rng.integers(lo, n - 1, size=count)
    return sorted({lo, n - 1, *(int(x) for x in points)})


def _scrambled(bars: Bars, cut: int, seed: int) -> Bars:
    """Same past, different future: prices after the cut are shuffled and rescaled."""
    rng = np.random.default_rng(seed)
    frame = bars.frame.copy()
    tail = frame.iloc[cut:].to_numpy(copy=True)
    tail = tail[rng.permutation(len(tail))]
    scale = np.exp(rng.normal(0, 0.05, size=(len(tail), 1)))
    tail[:, :4] *= scale
    frame.iloc[cut:] = tail
    return bars.with_frame(frame)


def _compare(full: pd.Series, other: pd.Series, cut: int) -> int | None:
    a, b = full.to_numpy()[:cut], other.to_numpy()[:cut]
    same = (np.isnan(a) & np.isnan(b)) | (np.abs(a - b) <= 1e-9)
    return None if same.all() else int(np.flatnonzero(~same)[0])


def audit(ref: StrategyRef, bars: Bars, *, cuts: int = 6, seed: int = 0) -> LookAheadReport:
    points = _cut_points(len(bars), strategy_warmup(ref), cuts, seed)
    labels = [bars.index[c - 1].date().isoformat() for c in points]
    variants: list[tuple[str, int, Bars]] = []
    for i, cut in enumerate(points):
        variants.append(("truncated", cut, bars.head(cut)))
        if cut < len(bars) - 1:
            variants.append(("altered", cut, _scrambled(bars, cut, seed + i)))
    if ref.kind == "python":
        from qrp.research.sandbox import run_strategy_many

        assert ref.code is not None
        outputs = run_strategy_many(ref.code, [bars, *(v[2] for v in variants)], ref.params)
        full, others = outputs[0], outputs[1:]
    else:
        full = generate_targets(ref, bars)
        others = [generate_targets(ref, v[2]) for v in variants]
    for (kind, cut, _), other in zip(variants, others, strict=True):
        where = _compare(full, other, cut)
        if where is not None:
            verb = "removed" if kind == "truncated" else "changed"
            return LookAheadReport(
                False,
                len(variants),
                labels,
                f"the signal of {bars.index[where].date()} changes when the bars after "
                f"{bars.index[cut - 1].date()} are {verb}",
            )
    return LookAheadReport(True, len(variants), labels)


def require_causal(ref: StrategyRef, bars: Bars) -> LookAheadReport:
    report = audit(ref, bars)
    if not report.passed:
        raise LookAheadError(f"{ref.label} looks ahead: {report.violation}")
    return report
