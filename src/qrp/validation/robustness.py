"""Stress tests: does the result survive worse costs, delays, noise and luck?"""

from __future__ import annotations

from itertools import pairwise
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from qrp.analytics.metrics import sharpe_ratio, simple_returns
from qrp.backtest.config import BacktestConfig
from qrp.backtest.engine import EngineResult, Panel
from qrp.backtest.runner import (
    build_panel,
    load_market,
    run_benchmark,
    simulate,
    start_position,
    strategy_targets,
)
from qrp.core.types import Bars
from qrp.data.catalog import Catalog
from qrp.strategies.library import STRATEGIES
from qrp.validation.sweep import quick_stats


class RobustnessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backtest: BacktestConfig
    cost_multipliers: list[float] = Field(
        default_factory=lambda: [0.0, 1.0, 2.0, 5.0, 10.0], max_length=10
    )
    delays: list[int] = Field(default_factory=lambda: [0, 1, 2, 5], max_length=8)
    noise_draws: int = Field(30, ge=0, le=200)
    noise_scale: float = Field(
        0.25, gt=0, le=2, description="Noise as a share of one-bar volatility"
    )
    random_draws: int = Field(200, ge=0, le=2000)
    bootstrap_draws: int = Field(2000, ge=0, le=20_000)
    block: int = Field(21, ge=1, le=252)
    seed: int = 11


def _scaled_costs(cfg: BacktestConfig, k: float) -> BacktestConfig:
    c = cfg.costs
    return cfg.model_copy(
        update={
            "costs": c.model_copy(
                update={
                    "commission_bps": min(c.commission_bps * k, 1000),
                    "commission_fixed": c.commission_fixed * k,
                    "commission_min": c.commission_min * k,
                    "slippage_bps": min(c.slippage_bps * k, 1000),
                }
            )
        }
    )


def _delay(targets: np.ndarray, bars: int) -> np.ndarray:
    if bars == 0:
        return targets
    out = np.full_like(targets, np.nan)
    out[bars:] = targets[:-bars]
    return out


def noisy(bars: Bars, scale: float, rng: np.random.Generator) -> Bars:
    """Multiply each bar by an independent error, keeping its open-high-low-close shape."""
    sigma = float(np.log(bars.close.where(bars.close > 0)).diff().std()) * scale
    factor = np.exp(rng.normal(0, sigma, len(bars)))
    frame = bars.frame.copy()
    for col in ("open", "high", "low", "close"):
        frame[col] = frame[col].to_numpy() * factor
    return bars.with_frame(frame)


def sharpe_difference(
    a: np.ndarray, b: np.ndarray, ppy: float, rf: float, draws: int, block: int, seed: int
) -> dict[str, Any] | None:
    """Paired circular block bootstrap of the difference between two Sharpe ratios."""
    sa, sb = sharpe_ratio(a, ppy, rf), sharpe_ratio(b, ppy, rf)
    if sa is None or sb is None or draws == 0:
        return None
    rng = np.random.default_rng(seed)
    t = len(a)
    count = int(np.ceil(t / block))
    out = np.empty(draws)
    for i in range(draws):
        rows = ((rng.integers(0, t, count)[:, None] + np.arange(block)) % t).ravel()[:t]
        x, y = sharpe_ratio(a[rows], ppy, rf), sharpe_ratio(b[rows], ppy, rf)
        out[i] = np.nan if x is None or y is None else x - y
    out = out[np.isfinite(out)]
    if len(out) < draws / 2:
        return None
    return {
        "strategy": sa,
        "benchmark": sb,
        "difference": sa - sb,
        "ci_low": float(np.quantile(out, 0.025)),
        "ci_high": float(np.quantile(out, 0.975)),
        "share_above_zero": float(np.mean(out > 0)),
        "draws": len(out),
    }


def _random_timing(
    cfg: RobustnessConfig,
    bars: list[Bars],
    panel: Panel,
    start: int,
    run: EngineResult,
    own: float | None,
) -> dict[str, Any] | None:
    """Sharpe ratios of random long/flat timing with the same exposure and holding period."""
    exposure = float(np.mean(run.gross_exposure > 1e-9))
    held = [
        ((t.exit_bar if t.exit_bar is not None else start + len(run.equity) - 1) - t.entry_bar)
        for t in [*run.trades, *run.open_trades]
    ]
    if own is None or not held or not 0.05 <= exposure <= 0.95 or cfg.random_draws == 0:
        return None
    params = {"exposure": exposure, "mean_holding": int(np.clip(round(np.mean(held)), 2, 1000))}
    generate = STRATEGIES["random_timing"].generate
    values = []
    for i in range(cfg.random_draws):
        columns = [
            generate(b, {**params, "seed": cfg.seed * 100_003 + i}).reindex(panel.index).to_numpy()
            for b in bars
        ]
        other = simulate(panel, np.column_stack(columns) / len(bars), cfg.backtest, start)
        value = sharpe_ratio(simple_returns(other.equity), panel.ppy, cfg.backtest.risk_free_rate)
        if value is not None:
            values.append(value)
    if not values:
        return None
    v = np.array(values)
    return {
        **params,
        "draws": len(v),
        "strategy": own,
        "median": float(np.median(v)),
        "p95": float(np.quantile(v, 0.95)),
        "p_value": float((1 + np.sum(v >= own)) / (1 + len(v))),
        "values": np.round(np.sort(v), 4).tolist(),
    }


def run_robustness(catalog: Catalog, cfg: RobustnessConfig) -> dict[str, Any]:
    base = cfg.backtest
    market = load_market(catalog, base)
    bars = market.bars[: len(base.datasets)]
    panel = build_panel(bars, base.end)
    start = start_position(panel.index, base.start)
    targets = strategy_targets(bars, base.strategy, panel.index, base.end)
    ppy, rf = panel.ppy, base.risk_free_rate
    run = simulate(panel, targets, base, start)
    bench, _ = run_benchmark(market, base, panel.index, start)
    own = quick_stats(run, ppy, rf)

    costs = [
        {
            "multiplier": k,
            **quick_stats(simulate(panel, targets, _scaled_costs(base, k), start), ppy, rf),
        }
        for k in cfg.cost_multipliers
    ]
    delays = [
        {"bars": d, **quick_stats(simulate(panel, _delay(targets, d), base, start), ppy, rf)}
        for d in cfg.delays
    ]

    rng = np.random.default_rng(cfg.seed)
    noise = []
    if base.strategy.kind != "python":  # each draw of custom code would need its own process
        for _ in range(cfg.noise_draws):
            shaken = [noisy(b, cfg.noise_scale, rng) for b in bars]
            signal = strategy_targets(shaken, base.strategy, panel.index, base.end)
            # Signals see the noisy prices; fills and valuation use the real ones.
            value = quick_stats(simulate(panel, signal, base, start), ppy, rf)["sharpe"]
            if value is not None:
                noise.append(value)

    periods = []
    edges = np.linspace(0, len(run.equity) - 1, 5).astype(int)
    for a, b in pairwise(edges):
        if b - a < 20:
            continue
        part, ref = run.equity[a : b + 1], bench.equity[a : b + 1]
        periods.append(
            {
                "start": run.index[a].isoformat(),
                "end": run.index[b].isoformat(),
                "return": float(part[-1] / part[0] - 1) if part[0] > 0 else None,
                "benchmark_return": float(ref[-1] / ref[0] - 1) if ref[0] > 0 else None,
                "sharpe": sharpe_ratio(simple_returns(part), ppy, rf),
                "benchmark_sharpe": sharpe_ratio(simple_returns(ref), ppy, rf),
            }
        )

    pnl = sorted((t.net_pnl for t in run.trades), reverse=True)
    profit = float(run.equity[-1] - run.equity[0])
    concentration = [
        {"removed": k, "net_profit": profit - float(sum(pnl[:k]))}
        for k in (0, 1, 3, 5)
        if k <= len(pnl)
    ]
    return {
        "base": own,
        "benchmark": quick_stats(bench, ppy, rf),
        "costs": costs,
        "delays": delays,
        "noise": {
            "scale": cfg.noise_scale,
            "draws": len(noise),
            "p5": float(np.quantile(noise, 0.05)),
            "median": float(np.median(noise)),
            "p95": float(np.quantile(noise, 0.95)),
        }
        if noise
        else None,
        "periods": periods,
        "best_trades_removed": concentration,
        "sharpe_difference": sharpe_difference(
            simple_returns(run.equity),
            simple_returns(bench.equity),
            ppy,
            rf,
            cfg.bootstrap_draws,
            cfg.block,
            cfg.seed,
        ),
        "random_timing": _random_timing(cfg, bars, panel, start, run, own["sharpe"]),
        "warnings": market.warnings,
    }
