"""Risk Center: assemble the full risk view of a weighted portfolio."""

from __future__ import annotations

from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from qrp.analytics.metrics import drawdown_series, drawdown_table
from qrp.backtest.config import BacktestConfig, Execution
from qrp.backtest.runner import histogram, load_market
from qrp.core.types import Frequency
from qrp.data.catalog import Catalog
from qrp.indicators.core import rolling_std
from qrp.portfolio.estimators import correlation, covariance, returns_matrix
from qrp.risk import measures, scenarios
from qrp.risk.limits import RiskLimits, evaluate


class RiskConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weights: dict[int, float] = Field(
        min_length=1, max_length=20, description="Dataset version id to weight"
    )
    start: str | None = None
    end: str | None = None
    frequency: Frequency | None = None
    capital: float = Field(100_000, gt=0)
    shocks: dict[int, float] = Field(
        default_factory=dict, description="Instant price moves, e.g. -0.1"
    )
    limits: RiskLimits = Field(default_factory=RiskLimits)
    allow_failed_quality: bool = False

    @model_validator(mode="after")
    def _check(self) -> RiskConfig:
        if all(w == 0 for w in self.weights.values()):
            raise ValueError("at least one weight must differ from zero")
        if not set(self.shocks) <= set(self.weights):
            raise ValueError("shocks refer to assets that are not in the portfolio")
        return self


def analyse_risk(catalog: Catalog, cfg: RiskConfig) -> dict[str, Any]:
    ids = list(cfg.weights)
    market = load_market(
        catalog,
        BacktestConfig(
            datasets=ids,
            start=cfg.start,
            end=cfg.end,
            frequency=cfg.frequency,
            execution=Execution.NEXT_CLOSE,
            allow_failed_quality=cfg.allow_failed_quality,
        ),
    )
    bars = [b.slice(cfg.start, cfg.end) for b in market.bars]
    table = returns_matrix(bars)
    ppy = max(b.periods_per_year for b in bars)
    w = np.array([cfg.weights[i] for i in ids])
    r = table.to_numpy()
    portfolio = r @ w  # constant weights, before costs
    equity = cfg.capital * np.concatenate([[1.0], np.cumprod(1 + portfolio)])
    index = bars[0].index[bars[0].index.isin(table.index)]
    first = table.index[0]
    before = bars[0].index[bars[0].index < first]
    full_index = index.insert(0, before[-1]) if len(before) else index.insert(0, first)
    cov = covariance(r, ppy, "sample")
    concentration = measures.concentration(w)
    table_var = measures.var_table(portfolio)
    dd = drawdown_series(equity)
    vol = float(portfolio.std(ddof=1) * np.sqrt(ppy))
    measured = {
        "max_gross_exposure": concentration["gross_exposure"],
        "max_position": concentration["largest_position"],
        "max_concentration": concentration["hhi"],
        "max_period_loss": max(table_var[0]["historical_var"], 0.0),
        "max_drawdown": float(dd.min()),
        "target_volatility": vol,
    }
    shocks = np.array([cfg.shocks.get(i, 0.0) for i in ids])
    window = min(60, max(len(portfolio) // 5, 5))
    series = table.assign(_p=portfolio)["_p"]
    rolling = (rolling_std(series, window) * np.sqrt(ppy)).to_numpy()
    symbols = list(table.columns)
    return {
        "symbols": symbols,
        "weights": w.tolist(),
        "start": table.index[0].isoformat(),
        "end": table.index[-1].isoformat(),
        "observations": len(r),
        "periods_per_year": ppy,
        "volatility": vol,
        "max_drawdown": float(dd.min()),
        "var": table_var,
        "var_backtest": measures.var_backtest(portfolio),
        "decomposition": [
            {"symbol": s, **d}
            for s, d in zip(symbols, measures.risk_decomposition(w, cov), strict=True)
        ],
        "correlation": correlation(cov).tolist(),
        "concentration": concentration,
        "alerts": evaluate(cfg.limits, measured),
        "scenarios": {
            "shock": {
                "pnl": scenarios.shock_loss(w, shocks),
                "by_asset": (w * shocks).tolist(),
                "shocks": shocks.tolist(),
            },
            "worst_windows": scenarios.worst_windows(table, w),
            "stress": scenarios.stress_table(w, cov, ppy),
        },
        "series": {
            "time": [t.isoformat() for t in table.index],
            "returns": np.round(portfolio, 8).tolist(),
            "drawdown": np.round(dd[1:], 8).tolist(),
            "rolling_volatility": [None if x != x else round(float(x), 6) for x in rolling],
        },
        "rolling_window": window,
        "drawdowns": drawdown_table(full_index, equity),
        "histogram": histogram(portfolio),
        "warnings": market.warnings,
        "assumptions": [
            "Weights stay constant, as if the portfolio were rebalanced on every bar at no cost.",
            "Historical VaR assumes that the future resembles the selected period.",
            "Component VaR uses a normal distribution with zero mean.",
        ],
    }
