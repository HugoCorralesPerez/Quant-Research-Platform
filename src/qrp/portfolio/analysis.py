"""Portfolio Lab: single-period analysis, estimation sensitivity and walk-forward simulation."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from qrp.analytics.metrics import drawdown_series
from qrp.backtest.config import BacktestConfig, Costs, Execution, Sizing
from qrp.backtest.runner import MarketData, build_panel, load_market, measure, simulate
from qrp.core.errors import ConfigError
from qrp.core.types import Frequency, PriceBasis, to_utc
from qrp.data.catalog import Catalog
from qrp.portfolio.estimators import (
    CovMethod,
    MeanMethod,
    correlation,
    covariance,
    expected_returns,
    returns_matrix,
)
from qrp.portfolio.optimizers import Bounds, Method, efficient_frontier, optimise

METHODS: list[Method] = [
    "equal_weight",
    "min_variance",
    "max_sharpe",
    "risk_parity",
    "mean_variance",
]
Schedule = Literal["weekly", "monthly", "quarterly", "yearly"]


class PortfolioConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    datasets: list[int] = Field(min_length=2, max_length=20)
    start: str | None = None
    end: str | None = None
    frequency: Frequency | None = None
    use_adjusted: bool = False
    min_weight: float = Field(0.0, ge=-1, le=1)
    max_weight: float = Field(1.0, gt=0, le=1)
    limits: dict[int, tuple[float, float]] = Field(
        default_factory=dict, description="Per dataset override"
    )
    mean_method: MeanMethod = "historical"
    cov_method: CovMethod = "ledoit_wolf"
    risk_free_rate: float = Field(0.0, ge=-0.1, le=1)
    risk_aversion: float = Field(5.0, gt=0, le=1000)
    methods: list[Method] = Field(default_factory=lambda: list(METHODS), min_length=1)
    custom_weights: dict[int, float] | None = None
    # Walk-forward simulation
    lookback: int = Field(252, ge=20, le=5000, description="Returns used at each rebalance")
    schedule: Schedule = "monthly"
    initial_capital: float = Field(100_000, gt=0)
    costs: Costs = Field(default_factory=Costs)
    execution: Execution | None = None
    # Sensitivity
    bootstrap_samples: int = Field(150, ge=0, le=1000)
    seed: int = 7
    allow_failed_quality: bool = False
    allow_mixed_basis: bool = False

    @model_validator(mode="after")
    def _weights(self) -> PortfolioConfig:
        if self.custom_weights is not None:
            if set(self.custom_weights) != set(self.datasets):
                raise ValueError("give one weight per selected asset")
            if abs(sum(self.custom_weights.values()) - 1) > 1e-6:
                raise ValueError("custom weights must add up to 1")
        return self

    def bounds(self) -> Bounds:
        lower = np.array(
            [self.limits.get(d, (self.min_weight, self.max_weight))[0] for d in self.datasets]
        )
        upper = np.array(
            [self.limits.get(d, (self.min_weight, self.max_weight))[1] for d in self.datasets]
        )
        out = Bounds(lower, upper)
        out.check()
        return out

    def as_backtest(self) -> BacktestConfig:
        execution = self.execution or Execution.NEXT_CLOSE
        return BacktestConfig(
            datasets=self.datasets,
            start=self.start,
            end=self.end,
            frequency=self.frequency,
            use_adjusted=self.use_adjusted,
            initial_capital=self.initial_capital,
            costs=self.costs,
            execution=execution,
            risk_free_rate=self.risk_free_rate,
            sizing=Sizing(rebalance_every=1),
            allow_failed_quality=self.allow_failed_quality,
            allow_mixed_basis=self.allow_mixed_basis,
        )


def describe_weights(w: np.ndarray, mu: np.ndarray, cov: np.ndarray, rf: float) -> dict[str, Any]:
    """Expected figures and diversification of one allocation, given the estimates."""
    variance = float(w @ cov @ w)
    vol = float(np.sqrt(max(variance, 0.0)))
    contributions = w * (cov @ w) / variance if variance > 0 else np.zeros_like(w)
    asset_vol = np.sqrt(np.diag(cov))
    gross = np.abs(w).sum()
    share = np.abs(w) / gross if gross else w
    risk_share = np.abs(contributions) / max(np.abs(contributions).sum(), 1e-300)
    return {
        "weights": w.tolist(),
        "expected_return": float(mu @ w),
        "volatility": vol,
        "sharpe": float((mu @ w - rf) / vol) if vol > 0 else None,
        "risk_contributions": contributions.tolist(),
        "diversification_ratio": float(np.abs(w) @ asset_vol / vol) if vol > 0 else None,
        "effective_assets": float(1.0 / np.sum(share**2)) if gross else None,
        "effective_risk_bets": float(1.0 / np.sum(risk_share**2)) if variance > 0 else None,
    }


def _block_rows(t: int, block: int, rng: np.random.Generator) -> np.ndarray:
    starts = rng.integers(0, t, size=int(np.ceil(t / block)))
    return ((starts[:, None] + np.arange(block)) % t).ravel()[:t]


def weight_sensitivity(
    returns: np.ndarray, ppy: float, cfg: PortfolioConfig, method: Method
) -> dict[str, Any] | None:
    """Re-estimate and re-optimise on block-bootstrapped histories of the same length.

    The spread of the weights shows how much of an allocation is estimation noise.
    """
    if method == "equal_weight" or cfg.bootstrap_samples == 0:
        return None
    rng = np.random.default_rng(cfg.seed)
    bounds = cfg.bounds()
    samples, failures = [], 0
    for _ in range(cfg.bootstrap_samples):
        r = returns[_block_rows(len(returns), 21, rng)]
        cov = covariance(r, ppy, cfg.cov_method)
        mu = expected_returns(r, ppy, cfg.mean_method, cov)
        try:
            samples.append(
                optimise(
                    method, mu, cov, bounds, rf=cfg.risk_free_rate, risk_aversion=cfg.risk_aversion
                )
            )
        except ConfigError:
            failures += 1
    if len(samples) < 10:
        return None
    w = np.array(samples)
    return {
        "p5": np.quantile(w, 0.05, axis=0).tolist(),
        "median": np.median(w, axis=0).tolist(),
        "p95": np.quantile(w, 0.95, axis=0).tolist(),
        "std": w.std(axis=0, ddof=1).tolist(),
        "samples": len(samples),
        "undefined": failures,
    }


def analyse(catalog: Catalog, cfg: PortfolioConfig) -> dict[str, Any]:
    """Estimates, allocations and frontier over the whole selected period (in-sample by nature)."""
    market = load_market(catalog, cfg.as_backtest())
    bars = [b.slice(cfg.start, cfg.end) for b in market.bars]
    returns = returns_matrix(bars)
    ppy = max(b.periods_per_year for b in bars)
    r = returns.to_numpy()
    bounds = cfg.bounds()
    cov = covariance(r, ppy, cfg.cov_method)
    mu = expected_returns(r, ppy, cfg.mean_method, cov)
    rf = cfg.risk_free_rate
    notes = list(market.warnings)
    allocations: dict[str, Any] = {}
    for method in cfg.methods:
        try:
            w = optimise(method, mu, cov, bounds, rf=rf, risk_aversion=cfg.risk_aversion)
        except ConfigError as exc:
            allocations[method] = {"error": str(exc)}
            continue
        item = describe_weights(w, mu, cov, rf)
        item["sensitivity"] = weight_sensitivity(r, ppy, cfg, method)
        allocations[method] = item
        if (
            method == "risk_parity"
            and ((w < bounds.lower - 1e-9) | (w > bounds.upper + 1e-9)).any()
        ):
            notes.append(
                "Risk parity does not take weight limits into account, and this solution exceeds them."
            )
    if cfg.custom_weights is not None:
        w = np.array([cfg.custom_weights[d] for d in cfg.datasets])
        allocations["custom"] = {**describe_weights(w, mu, cov, rf), "sensitivity": None}
    frontier = []
    for w in efficient_frontier(mu, cov, bounds):
        d = describe_weights(w, mu, cov, rf)
        frontier.append(
            {"return": d["expected_return"], "volatility": d["volatility"], "weights": d["weights"]}
        )
    years = len(r) / ppy
    se = np.sqrt(np.diag(cov) / years)
    return {
        "symbols": list(returns.columns),
        "observations": len(r),
        "start": returns.index[0].isoformat(),
        "end": returns.index[-1].isoformat(),
        "periods_per_year": ppy,
        "expected_returns": mu.tolist(),
        "expected_return_se": se.tolist(),
        "volatility": np.sqrt(np.diag(cov)).tolist(),
        "covariance": cov.tolist(),
        "correlation": correlation(cov).tolist(),
        "allocations": allocations,
        "frontier": frontier,
        "warnings": notes,
        "assumptions": [
            "Weights are optimal only for the estimates shown, which come from this same period.",
            f"With {years:.1f} years of data, the standard error of each expected return is close to volatility / √years, often as large as the return itself.",
            "Returns are treated as independent over time with stable means and covariances.",
        ],
    }


# -- walk-forward simulation -------------------------------------------------------------------------


def rebalance_mask(index: pd.DatetimeIndex, schedule: Schedule) -> np.ndarray:
    """True on the first bar of each new period, which is known without looking at the next bar."""
    code = {"weekly": "W-SUN", "monthly": "M", "quarterly": "Q", "yearly": "Y"}[schedule]
    period = index.tz_localize(None).to_period(code)
    out = np.zeros(len(index), dtype=bool)
    out[1:] = np.asarray(period[1:] != period[:-1])
    return out


def rolling_weights(
    prices: np.ndarray, rebalance: np.ndarray, method: Method, cfg: PortfolioConfig, ppy: float
) -> tuple[np.ndarray, int]:
    """Target weights at each rebalance date, estimated on the `lookback` returns before it.

    Other rows are NaN: the engine then leaves the holdings alone. Returns the matrix and the number
    of dates on which the optimiser had no solution and the previous weights were kept.
    """
    t, n = prices.shape
    out = np.full((t, n), np.nan)
    bounds = cfg.bounds()
    skipped = 0
    for i in np.flatnonzero(rebalance):
        if i < cfg.lookback:
            continue
        window = prices[i - cfg.lookback : i + 1]
        r = window[1:] / window[:-1] - 1.0
        try:
            if method == "equal_weight":
                out[i] = optimise(method, np.zeros(n), np.eye(n), bounds)
                continue
            cov = covariance(r, ppy, cfg.cov_method)
            mu = expected_returns(r, ppy, cfg.mean_method, cov)
            out[i] = optimise(
                method, mu, cov, bounds, rf=cfg.risk_free_rate, risk_aversion=cfg.risk_aversion
            )
        except ConfigError:
            skipped += 1
    return out, skipped


def simulate_portfolios(
    catalog: Catalog, cfg: PortfolioConfig, market: MarketData | None = None
) -> dict[str, Any]:
    """Run each method through the backtesting engine, re-estimating at every rebalance."""
    base = cfg.as_backtest()
    market = market or load_market(catalog, base)
    bars = market.bars
    if cfg.execution is None and not any(b.close_only for b in bars):
        base = base.model_copy(update={"execution": Execution.NEXT_OPEN})
    # Common dates only, so that every asset has a price at each decision and fill.
    index = bars[0].index
    for b in bars[1:]:
        index = index.intersection(b.index)
    bars = [b.with_frame(b.frame.loc[index]) for b in bars]
    panel = build_panel(bars, cfg.end)
    prices = panel.close
    if not (prices > 0).all():
        raise ConfigError("percentage returns need positive prices")
    mask = rebalance_mask(panel.index, cfg.schedule)
    lo = to_utc(cfg.start)
    earliest = max(cfg.lookback, 0 if lo is None else int(panel.index.searchsorted(lo)))
    dates = np.flatnonzero(mask & (np.arange(len(mask)) >= earliest))
    if len(dates) < 2:
        raise ConfigError("the period is too short for this lookback and rebalancing schedule")
    first = int(dates[0])
    notes = list(market.warnings)
    results: dict[str, Any] = {}

    def record(name: str, targets: np.ndarray, sizing: Sizing) -> None:
        run = simulate(panel, targets, base.model_copy(update={"sizing": sizing}), first)
        benchmark = results.get("buy_and_hold", {}).get("_equity")
        results[name] = {
            "_equity": run.equity,
            "equity": np.round(run.equity, 4).tolist(),
            "drawdown": np.round(drawdown_series(run.equity), 8).tolist(),
            "metrics": measure(run, panel.index, panel.ppy, cfg.risk_free_rate, benchmark),
            "weights": np.round(run.weights, 5).tolist(),
        }

    n = len(bars)
    hold = np.full(prices.shape, np.nan)
    hold[first] = 1.0 / n
    record("buy_and_hold", hold, Sizing())
    for method in cfg.methods:
        targets, skipped = rolling_weights(prices, mask, method, cfg, panel.ppy)
        if np.isnan(targets[first:]).all():
            results[method] = {"error": "the optimiser had no solution on any rebalance date"}
            continue
        record(
            method,
            targets,
            Sizing(
                rebalance_every=1,
                max_leverage=max(1.0, float(np.nanmax(np.abs(targets).sum(axis=1)))),
            ),
        )
        if skipped:
            notes.append(
                f"{method.replace('_', ' ').capitalize()}: no solution on {skipped} rebalance dates; the previous weights were kept."
            )
    if cfg.custom_weights is not None:
        w = np.array([cfg.custom_weights[d] for d in cfg.datasets])
        targets = np.full(prices.shape, np.nan)
        targets[dates] = w
        record(
            "custom",
            targets,
            Sizing(rebalance_every=1, max_leverage=max(1.0, float(np.abs(w).sum()))),
        )
    for item in results.values():
        item.pop("_equity", None)
    bases = {b.price_basis for b in bars}
    if PriceBasis.NOT_APPLICABLE not in bases and PriceBasis.TOTAL_RETURN not in bases:
        notes.append(
            "Prices exclude dividends, which affects assets with different payouts unequally."
        )
    return {
        "symbols": panel.symbols,
        "time": [x.isoformat() for x in panel.index[first:]],
        "rebalances": len(dates),
        "execution": base.execution.value,
        "results": results,
        "warnings": notes,
        "assumptions": [
            f"Weights are re-estimated on the first bar of each period from the previous {cfg.lookback} returns only.",
            "Costs, execution and accounting are those of the backtesting engine.",
            "Buy and Hold starts with equal weights on the same date and never rebalances.",
        ],
    }
