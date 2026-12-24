"""Parameter sweeps, sensitivity maps and holdout evaluation."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from qrp.analytics.metrics import (
    deflated_sharpe,
    drawdown_series,
    expected_max_sharpe,
    sharpe_ratio,
    simple_returns,
)
from qrp.backtest.config import BacktestConfig
from qrp.backtest.engine import EngineResult, Panel
from qrp.backtest.runner import (
    MarketData,
    build_panel,
    load_market,
    result_payload,
    run_backtest,
    run_benchmark,
    simulate,
    start_position,
    strategy_targets,
)
from qrp.core.errors import ConfigError
from qrp.core.types import to_utc
from qrp.data.catalog import Catalog
from qrp.validation.overfitting import probability_of_overfitting

Objective = Literal["sharpe", "cagr", "calmar", "total_return"]
MAX_COMBINATIONS = 900


class SweepConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backtest: BacktestConfig
    grid: dict[str, list[float]] = Field(min_length=1, max_length=4)
    objective: Objective = "sharpe"

    @model_validator(mode="after")
    def _size(self) -> SweepConfig:
        if any(not v for v in self.grid.values()):
            raise ValueError("every parameter needs at least one value")
        if any(len(set(v)) != len(v) for v in self.grid.values()):
            raise ValueError("a parameter value is repeated")
        total = int(np.prod([len(v) for v in self.grid.values()]))
        if total > MAX_COMBINATIONS:
            raise ValueError(f"{total} combinations exceed the limit of {MAX_COMBINATIONS}")
        return self

    def combinations(self) -> list[dict[str, float]]:
        names = list(self.grid)
        return [dict(zip(names, v, strict=True)) for v in itertools.product(*self.grid.values())]


@dataclass
class Prepared:
    """Data and causal targets of every combination, computed once and reused over many windows."""

    market: MarketData
    panel: Panel
    combos: list[dict[str, float]]
    targets: list[np.ndarray]
    invalid: list[dict[str, Any]]


def prepare(
    catalog: Catalog,
    cfg: BacktestConfig,
    combos: list[dict[str, float]],
    market: MarketData | None = None,
) -> Prepared:
    market = market or load_market(catalog, cfg)
    bars = market.bars[: len(cfg.datasets)]
    panel = build_panel(bars, cfg.end)
    valid, targets, invalid = [], [], []
    for combo in combos:
        try:
            targets.append(
                strategy_targets(bars, cfg.strategy.with_params(combo), panel.index, cfg.end)
            )
            valid.append(combo)
        except ConfigError as exc:
            invalid.append({"params": combo, "reason": str(exc)})
    if not valid:
        raise ConfigError(
            f"no parameter combination is valid: {invalid[0]['reason'] if invalid else ''}"
        )
    return Prepared(market, panel, valid, targets, invalid)


def quick_stats(run: EngineResult, ppy: float, rf: float) -> dict[str, float | None]:
    """The few figures a sweep needs, without the full report."""
    r = simple_returns(run.equity)
    years = (run.index[-1] - run.index[0]).total_seconds() / (365.25 * 86400)
    total = float(run.equity[-1] / run.equity[0] - 1)
    cagr = float(max(1 + total, 0) ** (1 / years) - 1) if years > 0 else None
    mdd = float(drawdown_series(run.equity).min())
    return {
        "total_return": total,
        "cagr": cagr,
        "sharpe": sharpe_ratio(r, ppy, rf),
        "volatility": float(np.std(r, ddof=1) * np.sqrt(ppy)) if len(r) > 1 else None,
        "max_drawdown": mdd,
        "calmar": cagr / abs(mdd) if cagr is not None and mdd < 0 else None,
        "trades": float(len(run.trades)),
        "exposure": float(np.mean(run.gross_exposure > 1e-9)),
    }


def window(panel: Panel, stop: int) -> Panel:
    """First `stop` bars. The engine never sees anything after them."""
    return Panel(
        panel.index[:stop],
        panel.symbols,
        panel.open[:stop],
        panel.high[:stop],
        panel.low[:stop],
        panel.close[:stop],
        panel.close_only,
        panel.ppy,
    )


def evaluate_all(
    prep: Prepared, cfg: BacktestConfig, start: int, stop: int
) -> tuple[list[dict[str, float | None]], np.ndarray]:
    """Statistics and bar returns of every combination on bars [start, stop)."""
    part = window(prep.panel, stop)
    rows, returns = [], []
    for targets in prep.targets:
        run = simulate(part, targets[:stop], cfg, start)
        rows.append(quick_stats(run, prep.panel.ppy, cfg.risk_free_rate))
        returns.append(simple_returns(run.equity))
    return rows, np.array(returns)


def pick_best(rows: list[dict[str, float | None]], objective: str) -> int:
    """Highest objective. Ties go to the first combination, so the choice is deterministic."""
    values = [-np.inf if r[objective] is None else float(r[objective]) for r in rows]  # type: ignore[arg-type]
    best = int(np.argmax(values))
    if values[best] == -np.inf:
        raise ConfigError(f"{objective} is undefined for every combination in this period")
    return best


def _heatmap(
    grid: dict[str, list[float]],
    combos: list[dict[str, float]],
    rows: list[dict[str, float | None]],
    objective: str,
) -> dict[str, Any] | None:
    if len(grid) != 2:
        return None
    (x_name, xs), (y_name, ys) = grid.items()
    lookup = {(c[x_name], c[y_name]): r[objective] for c, r in zip(combos, rows, strict=True)}
    return {
        "x_name": x_name,
        "y_name": y_name,
        "x": xs,
        "y": ys,
        "values": [[lookup.get((x, y)) for x in xs] for y in ys],
    }


def _neighbours(
    grid: dict[str, list[float]],
    combos: list[dict[str, float]],
    rows: list[dict[str, float | None]],
    best: int,
    objective: str,
) -> list[float]:
    """Objective of the combinations one grid step away from the best one."""
    ranks = {name: {v: i for i, v in enumerate(sorted(vs))} for name, vs in grid.items()}
    origin = {n: ranks[n][combos[best][n]] for n in grid}
    out = []
    for i, combo in enumerate(combos):
        distance = max(abs(ranks[n][combo[n]] - origin[n]) for n in grid)
        value = rows[i][objective]
        if distance == 1 and value is not None:
            out.append(float(value))
    return out


def run_sweep(
    catalog: Catalog, cfg: SweepConfig, market: MarketData | None = None
) -> dict[str, Any]:
    """Evaluate a grid on one period. In-sample by construction, and labelled as such."""
    base = cfg.backtest
    prep = prepare(catalog, base, cfg.combinations(), market)
    start = start_position(prep.panel.index, base.start)
    stop = len(prep.panel.index)
    rows, returns = evaluate_all(prep, base, start, stop)
    best = pick_best(rows, cfg.objective)
    bench, _ = run_benchmark(prep.market, base, prep.panel.index, start)
    bench_stats = quick_stats(bench, prep.panel.ppy, base.risk_free_rate)
    objective = [r[cfg.objective] for r in rows]
    values = np.array([np.nan if v is None else v for v in objective], dtype=float)
    sharpes = [float(r["sharpe"]) for r in rows if r["sharpe"] is not None]
    near = _neighbours(cfg.grid, prep.combos, rows, best, cfg.objective)
    ref = bench_stats[cfg.objective]
    ppy, rf = prep.panel.ppy, base.risk_free_rate
    return {
        "objective": cfg.objective,
        "grid": cfg.grid,
        "start": prep.panel.index[start].isoformat(),
        "end": prep.panel.index[-1].isoformat(),
        "rows": [{"params": c, **r} for c, r in zip(prep.combos, rows, strict=True)],
        "invalid": prep.invalid,
        "best": {"params": prep.combos[best], **rows[best]},
        "benchmark": bench_stats,
        "heatmap": _heatmap(cfg.grid, prep.combos, rows, cfg.objective),
        "robustness": {
            "combinations": len(rows),
            "median": float(np.nanmedian(values)),
            "iqr": [float(np.nanquantile(values, q)) for q in (0.25, 0.75)],
            "share_positive": float(np.nanmean(values > 0)),
            "share_above_benchmark": None if ref is None else float(np.nanmean(values > ref)),
            "best": float(values[best]),
            "neighbour_mean": float(np.mean(near)) if near else None,
            "expected_best_by_luck": expected_max_sharpe(sharpes),
            "deflated_sharpe": deflated_sharpe(returns[best], sharpes, ppy, rf)
            if len(sharpes) > 1
            else None,
            "pbo": probability_of_overfitting(returns, ppy, rf) if len(rows) > 1 else None,
        },
        "warnings": prep.market.warnings,
        "assumptions": [
            "Every figure here is in-sample. The best cell is chosen after seeing the results, so it overstates what to expect.",
            "The deflated Sharpe ratio and the probability of overfitting account for this grid, not for other ideas tried before it.",
        ],
    }


# -- holdout -----------------------------------------------------------------------------------------


class HoldoutConfig(BaseModel):
    """Choose parameters before `split` and evaluate them after it."""

    model_config = ConfigDict(extra="forbid")

    backtest: BacktestConfig
    grid: dict[str, list[float]] = Field(min_length=1, max_length=4)
    objective: Objective = "sharpe"
    split: str = Field(description="First date of the out-of-sample period")

    def sweep(self) -> SweepConfig:
        """In-sample sweep. Its data ends the day before the split."""
        split = to_utc(self.split)
        assert split is not None
        end = (split - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        return SweepConfig(
            backtest=self.backtest.model_copy(update={"end": end}),
            grid=self.grid,
            objective=self.objective,
        )


def run_holdout(catalog: Catalog, cfg: HoldoutConfig) -> dict[str, Any]:
    base = cfg.backtest
    for bound, name in ((base.start, "start"), (base.end, "end")):
        if bound and (
            (name == "start" and bound >= cfg.split) or (name == "end" and bound <= cfg.split)
        ):
            raise ConfigError("the split must fall inside the selected period")
    market = load_market(catalog, base)
    in_sample = run_sweep(catalog, cfg.sweep(), market)
    chosen = in_sample["best"]["params"]
    after = base.model_copy(update={"start": cfg.split})
    selected = run_backtest(
        catalog,
        after.model_copy(update={"strategy": base.strategy.with_params(chosen)}),
        market=market,
    )
    declared = run_backtest(catalog, after, market=market)
    is_config = cfg.sweep().backtest
    declared_is = run_backtest(catalog, is_config, market=market)
    ranks = _rank_persistence(catalog, cfg, market, in_sample)
    return {
        "split": cfg.split,
        "in_sample": in_sample,
        "selected_params": chosen,
        "declared_params": {k: base.strategy.params.get(k) for k in cfg.grid},
        "declared_in_sample": declared_is.metrics,
        "benchmark_in_sample": declared_is.benchmark_metrics,
        "out_of_sample": result_payload(selected),
        "declared_out_of_sample": result_payload(declared),
        "rank_persistence": ranks,
        "assumptions": [
            "Parameters were chosen only with data before the split.",
            "The out-of-sample period is unbiased only the first time it is used. Repeating the test after changing the strategy turns it into in-sample data.",
        ],
    }


def _rank_persistence(
    catalog: Catalog, cfg: HoldoutConfig, market: MarketData, in_sample: dict[str, Any]
) -> dict[str, Any]:
    """Do the combinations that did well before the split also do well after it?"""
    from scipy import stats

    prep = prepare(catalog, cfg.backtest, [r["params"] for r in in_sample["rows"]], market)
    start = start_position(prep.panel.index, cfg.split)
    rows, _ = evaluate_all(prep, cfg.backtest, start, len(prep.panel.index))
    before = [r[cfg.objective] for r in in_sample["rows"]]
    after = [r[cfg.objective] for r in rows]
    pairs = [(a, b) for a, b in zip(before, after, strict=True) if a is not None and b is not None]
    corr = None
    if len(pairs) > 3:
        value = float(stats.spearmanr(*zip(*pairs, strict=True)).statistic)
        corr = value if value == value else None
    return {
        "rank_correlation": corr,
        "points": [
            {"params": r["params"], "in_sample": a, "out_of_sample": b}
            for r, a, b in zip(in_sample["rows"], before, after, strict=True)
        ],
        "heatmap": _heatmap(cfg.grid, prep.combos, rows, cfg.objective),
    }
