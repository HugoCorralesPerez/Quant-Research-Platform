"""Every kind of analysis the platform can run, store and repeat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from qrp.analytics.metrics import value_of
from qrp.backtest.config import BacktestConfig
from qrp.backtest.runner import result_payload, run_backtest
from qrp.data.catalog import Catalog
from qrp.ml.lab import MLConfig, run_ml
from qrp.montecarlo.engine import MonteCarloConfig, simulate_returns
from qrp.portfolio.analysis import PortfolioConfig, simulate_portfolios
from qrp.risk.service import RiskConfig, analyse_risk
from qrp.validation.robustness import RobustnessConfig, run_robustness
from qrp.validation.sweep import HoldoutConfig, SweepConfig, run_holdout, run_sweep
from qrp.validation.walkforward import WalkForwardConfig, run_walk_forward

HEADLINE = [
    "total_return",
    "cagr",
    "volatility",
    "sharpe",
    "sortino",
    "calmar",
    "max_drawdown",
    "var_95",
    "total_trades",
    "win_rate",
    "profit_factor",
    "exposure",
    "turnover",
    "cost_drag",
    "excess_return",
]


class MonteCarloRun(BaseModel):
    """Simulate the future of a backtest, from the returns it produced."""

    model_config = ConfigDict(extra="forbid")

    backtest: BacktestConfig
    simulation: MonteCarloConfig = Field(default_factory=MonteCarloConfig)


def _headline(metrics: dict[str, dict[str, Any]]) -> dict[str, float | None]:
    return {k: value_of(metrics, k) for k in HEADLINE if k in metrics}


def _backtest(catalog: Catalog, cfg: BacktestConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = result_payload(run_backtest(catalog, cfg))
    return payload, _headline(payload["metrics"])


def _sweep(catalog: Catalog, cfg: SweepConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    out = run_sweep(catalog, cfg)
    best = out["best"]
    r = out["robustness"]
    return out, {
        "sharpe": best["sharpe"],
        "cagr": best["cagr"],
        "max_drawdown": best["max_drawdown"],
        "combinations": r["combinations"],
        "deflated_sharpe": r["deflated_sharpe"],
    }


def _holdout(catalog: Catalog, cfg: HoldoutConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    out = run_holdout(catalog, cfg)
    return out, _headline(out["out_of_sample"]["metrics"])


def _walk_forward(
    catalog: Catalog, cfg: WalkForwardConfig
) -> tuple[dict[str, Any], dict[str, Any]]:
    out = run_walk_forward(catalog, cfg)
    return out, {**_headline(out["result"]["metrics"]), "efficiency": out["efficiency"]}


def _robustness(catalog: Catalog, cfg: RobustnessConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    out = run_robustness(catalog, cfg)
    base = out["base"]
    timing = out["random_timing"]
    return out, {
        "sharpe": base["sharpe"],
        "max_drawdown": base["max_drawdown"],
        "random_timing_p": timing and timing["p_value"],
    }


def _portfolio(catalog: Catalog, cfg: PortfolioConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    out = simulate_portfolios(catalog, cfg)
    sharpes = {
        k: value_of(v["metrics"], "sharpe") for k, v in out["results"].items() if "metrics" in v
    }
    return out, {f"sharpe_{k}": v for k, v in sharpes.items()}


def _risk(catalog: Catalog, cfg: RiskConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    out = analyse_risk(catalog, cfg)
    return out, {
        "volatility": out["volatility"],
        "max_drawdown": out["max_drawdown"],
        "var_95": out["var"][0]["historical_var"],
    }


def _monte_carlo(catalog: Catalog, cfg: MonteCarloRun) -> tuple[dict[str, Any], dict[str, Any]]:
    result = run_backtest(catalog, cfg.backtest)
    out = simulate_returns(result.returns, result.ppy, cfg.simulation)
    out["warnings"] = result.warnings
    first = next((r for r in out["results"] if "error" not in r), None)
    summary = (
        {}
        if first is None
        else {
            "median_return": first["total_return"]["p50"],
            "p5_return": first["total_return"]["p5"],
            "probability_of_loss": first["probability_of_loss"],
        }
    )
    return out, summary


def _ml(catalog: Catalog, cfg: MLConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    out = run_ml(catalog, cfg)
    summary = {k: v for k, v in out["test"][out["selected"]].items() if v is not None}
    if out["trading"]:
        summary["trading_sharpe"] = value_of(out["trading"]["metrics"], "sharpe")
    return out, summary


@dataclass(frozen=True)
class RunKind:
    id: str
    label: str
    config: type[BaseModel]
    execute: Callable[[Catalog, Any], tuple[dict[str, Any], dict[str, Any]]]
    datasets: Callable[[Any], list[int]]
    backtest: Callable[[Any], BacktestConfig | None]
    seed: Callable[[Any], int | None]


def _bt_ids(cfg: BacktestConfig) -> list[int]:
    extra = [] if cfg.benchmark is None or cfg.benchmark in cfg.datasets else [cfg.benchmark]
    return [*cfg.datasets, *extra]


RUNS: dict[str, RunKind] = {
    k.id: k
    for k in [
        RunKind(
            "backtest",
            "Backtest",
            BacktestConfig,
            _backtest,
            _bt_ids,
            lambda c: c,
            lambda c: c.strategy.params.get("seed"),
        ),
        RunKind(
            "sweep",
            "Parameter sweep",
            SweepConfig,
            _sweep,
            lambda c: _bt_ids(c.backtest),
            lambda c: c.backtest,
            lambda c: None,
        ),
        RunKind(
            "holdout",
            "Out-of-sample test",
            HoldoutConfig,
            _holdout,
            lambda c: _bt_ids(c.backtest),
            lambda c: c.backtest,
            lambda c: None,
        ),
        RunKind(
            "walk_forward",
            "Walk-forward",
            WalkForwardConfig,
            _walk_forward,
            lambda c: _bt_ids(c.backtest),
            lambda c: c.backtest,
            lambda c: None,
        ),
        RunKind(
            "robustness",
            "Robustness",
            RobustnessConfig,
            _robustness,
            lambda c: _bt_ids(c.backtest),
            lambda c: c.backtest,
            lambda c: c.seed,
        ),
        RunKind(
            "portfolio",
            "Portfolio simulation",
            PortfolioConfig,
            _portfolio,
            lambda c: list(c.datasets),
            lambda c: c.as_backtest(),
            lambda c: c.seed,
        ),
        RunKind(
            "risk",
            "Risk analysis",
            RiskConfig,
            _risk,
            lambda c: list(c.weights),
            lambda c: None,
            lambda c: None,
        ),
        RunKind(
            "monte_carlo",
            "Monte Carlo",
            MonteCarloRun,
            _monte_carlo,
            lambda c: _bt_ids(c.backtest),
            lambda c: c.backtest,
            lambda c: c.simulation.seed,
        ),
        RunKind(
            "ml",
            "Machine learning",
            MLConfig,
            _ml,
            lambda c: [c.dataset],
            lambda c: None,
            lambda c: c.seed,
        ),
    ]
}


def canonical(value: Any, digits: int = 9) -> Any:
    """Round to significant digits so that a hash survives harmless last-bit differences."""
    if isinstance(value, dict):
        return {str(k): canonical(v, digits) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [canonical(v, digits) for v in value]
    if isinstance(value, float | np.floating):
        return None if not np.isfinite(value) else float(f"{float(value):.{digits}g}") + 0.0
    if isinstance(value, np.integer):
        return int(value)
    return value
