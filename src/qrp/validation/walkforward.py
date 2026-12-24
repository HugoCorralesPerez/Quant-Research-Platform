"""Walk-forward optimisation: re-select parameters on past data and trade the next period with them."""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from qrp.backtest.config import BacktestConfig
from qrp.backtest.runner import result_payload, run_backtest, start_position
from qrp.core.errors import ConfigError
from qrp.data.catalog import Catalog
from qrp.validation.sweep import Objective, SweepConfig, evaluate_all, pick_best, prepare


class WalkForwardConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backtest: BacktestConfig
    grid: dict[str, list[float]] = Field(min_length=1, max_length=4)
    objective: Objective = "sharpe"
    train_bars: int = Field(1280, ge=60)
    test_bars: int = Field(256, ge=10)
    mode: Literal["rolling", "anchored"] = "rolling"


def folds(n: int, first: int, train: int, test: int, mode: str) -> list[tuple[int, int, int]]:
    """(train start, test start, test stop). Training always ends where the test begins."""
    out = []
    cut = first + train
    while cut + 1 < n:
        stop = min(cut + test, n)
        if stop - cut >= max(test // 2, 5):  # a very short last fold says little
            out.append((first if mode == "anchored" else cut - train, cut, stop))
        cut += test
    return out


def run_walk_forward(catalog: Catalog, cfg: WalkForwardConfig) -> dict[str, Any]:
    """Returns the folds and one continuous out-of-sample backtest.

    The targets of the parameters chosen for each fold are joined and traded as a single account, so
    switching parameters costs what it would cost in practice.
    """
    base = cfg.backtest
    combos = SweepConfig(backtest=base, grid=cfg.grid, objective=cfg.objective).combinations()
    prep = prepare(catalog, base, combos)
    n = len(prep.panel.index)
    first = start_position(prep.panel.index, base.start)
    plan = folds(n, first, cfg.train_bars, cfg.test_bars, cfg.mode)
    if len(plan) < 2:
        raise ConfigError("the period is too short for these training and test windows")
    stitched = np.full(prep.targets[0].shape, np.nan)
    rows: list[dict[str, Any]] = []
    for a, b, c in plan:
        train_stats, _ = evaluate_all(prep, base, a, b)
        best = pick_best(train_stats, cfg.objective)
        test_stats, _ = evaluate_all(prep, base, b, c)
        stitched[b:c] = prep.targets[best][b:c]
        oos = [x[cfg.objective] for x in test_stats]
        defined = [x for x in oos if x is not None]
        rows.append(
            {
                "train_start": prep.panel.index[a].isoformat(),
                "test_start": prep.panel.index[b].isoformat(),
                "test_end": prep.panel.index[c - 1].isoformat(),
                "params": prep.combos[best],
                "in_sample": train_stats[best],
                "out_of_sample": test_stats[best],
                "median_out_of_sample": float(np.median(defined)) if defined else None,
            }
        )
    start, stop = plan[0][1], plan[-1][2]
    period = {
        "start": prep.panel.index[start].isoformat(),
        "end": prep.panel.index[stop - 1].isoformat(),
    }
    oos_config = base.model_copy(update=period)
    result = run_backtest(catalog, oos_config, market=prep.market, targets=stitched[:stop])
    fixed = run_backtest(catalog, oos_config, market=prep.market)
    is_values = [
        r["in_sample"][cfg.objective] for r in rows if r["in_sample"][cfg.objective] is not None
    ]
    oos_values = [
        r["out_of_sample"][cfg.objective]
        for r in rows
        if r["out_of_sample"][cfg.objective] is not None
    ]
    choices = Counter(tuple(r["params"].items()) for r in rows)
    mean_is = float(np.mean(is_values)) if is_values else None
    mean_oos = float(np.mean(oos_values)) if oos_values else None
    return {
        "objective": cfg.objective,
        "mode": cfg.mode,
        "folds": rows,
        "mean_in_sample": mean_is,
        "mean_out_of_sample": mean_oos,
        "efficiency": mean_oos / mean_is
        if mean_is and mean_oos is not None and mean_is > 0
        else None,
        "distinct_choices": len(choices),
        "most_common": {
            "params": dict(choices.most_common(1)[0][0]),
            "folds": choices.most_common(1)[0][1],
        },
        "result": result_payload(result),
        "fixed_result": result_payload(fixed),
        "assumptions": [
            "Each fold chooses parameters only with bars before its test window.",
            "The grid itself and the choice of strategy were made with knowledge of history, which this procedure cannot undo.",
        ],
    }
