"""Monte Carlo simulation of return paths.

Simulated paths describe what a statistical model of the past implies. They do not predict.

A portfolio with constant weights is simulated through its own return series. That is exactly
equivalent to resampling whole rows of the asset return matrix, so cross-asset dependence is kept.
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy import stats

from qrp.core.errors import ConfigError

SimMethod = Literal["bootstrap", "block_bootstrap", "parametric", "historical"]
METHODS: list[SimMethod] = ["bootstrap", "block_bootstrap", "parametric", "historical"]
PERCENTILES = (5, 25, 50, 75, 95)
_CHUNK_CELLS = 5_000_000  # about 40 MB of float64 per chunk

DESCRIPTIONS: dict[str, dict[str, str]] = {
    "bootstrap": {
        "name": "IID bootstrap",
        "how": "Draws single past returns with replacement.",
        "assumes": "Returns are independent over time. Volatility clustering is lost, so long drawdowns are underestimated.",
    },
    "block_bootstrap": {
        "name": "Circular block bootstrap",
        "how": "Draws blocks of consecutive past returns with replacement.",
        "assumes": "Dependence beyond the block length does not matter. Keeps short-term clustering.",
    },
    "parametric": {
        "name": "Parametric",
        "how": "Draws from a normal or Student-t distribution with the mean and volatility of past returns. The Student-t also matches their kurtosis.",
        "assumes": "Returns are independent and follow the chosen distribution, which has no skewness.",
    },
    "historical": {
        "name": "Historical return resampling",
        "how": "Replays real stretches of history of the full horizon, starting at random dates.",
        "assumes": "Only paths that already happened are possible. The stretches overlap, so there are few independent ones.",
    },
}


class Scenario(BaseModel):
    name: str = Field("Base", max_length=60)
    drift_shift: float = Field(0.0, ge=-1, le=1, description="Added to the annual mean return")
    volatility_multiplier: float = Field(1.0, gt=0, le=5)


class MonteCarloConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    methods: list[SimMethod] = Field(default_factory=lambda: list(METHODS), min_length=1)
    horizon: int = Field(252, ge=2, le=2520)
    paths: int = Field(5000, ge=100, le=100_000)
    block: int = Field(21, ge=2, le=252)
    distribution: Literal["normal", "student_t"] = "student_t"
    initial_capital: float = Field(100_000, gt=0)
    drawdown_threshold: float = Field(0.2, gt=0, lt=1)
    scenarios: list[Scenario] = Field(
        default_factory=lambda: [Scenario()], min_length=1, max_length=5
    )
    seed: int = Field(42, ge=0)


def fit_student_t(r: np.ndarray) -> tuple[float, float, float]:
    """Degrees of freedom, location and scale with the mean, variance and kurtosis of the data.

    Matching moments keeps the simulated volatility equal to the historical one. Maximum likelihood
    does not: the bars without a position put a spike at zero, and the fit answers with extreme
    tails that can double the volatility.
    """
    mean, sd = float(r.mean()), float(r.std(ddof=1))
    excess = float(stats.kurtosis(r, bias=False)) if sd > 0 else 0.0
    df = min(4 + 6 / excess, 200.0) if excess > 0 else 200.0
    return df, mean, sd * float(np.sqrt((df - 2) / df))


def draw(
    r: np.ndarray,
    method: SimMethod,
    paths: int,
    horizon: int,
    rng: np.random.Generator,
    *,
    block: int = 21,
    distribution: str = "normal",
    fit: tuple[float, float, float] | None = None,
) -> np.ndarray:
    """Matrix of simulated returns, one path per row."""
    t = len(r)
    if method == "bootstrap":
        return r[rng.integers(0, t, size=(paths, horizon))]
    if method == "block_bootstrap":
        count = int(np.ceil(horizon / block))
        starts = rng.integers(0, t, size=(paths, count))
        rows = (starts[:, :, None] + np.arange(block)) % t
        return r[rows.reshape(paths, -1)[:, :horizon]]
    if method == "historical":
        if t < horizon:
            raise ConfigError(
                f"historical resampling needs at least {horizon} returns and there are {t}"
            )
        starts = rng.integers(0, t - horizon + 1, size=paths)
        return r[starts[:, None] + np.arange(horizon)]
    if distribution == "normal":
        return rng.normal(r.mean(), r.std(ddof=1), size=(paths, horizon))
    df, loc, scale = fit or fit_student_t(r)
    return loc + scale * rng.standard_t(df, size=(paths, horizon))


def _summarise(terminal: np.ndarray, drawdown: np.ndarray, cfg: MonteCarloConfig) -> dict[str, Any]:
    total = terminal / cfg.initial_capital - 1
    n = len(total)
    loss = float(np.mean(total < 0))
    deep = float(np.mean(drawdown <= -cfg.drawdown_threshold))
    cut = np.quantile(total, 0.05)
    return {
        "terminal": {f"p{p}": float(np.percentile(terminal, p)) for p in PERCENTILES},
        "total_return": {f"p{p}": float(np.percentile(total, p)) for p in PERCENTILES},
        "mean_return": float(total.mean()),
        # Drawdowns are negative: p5 is one of the deepest and p95 one of the mildest.
        "max_drawdown": {f"p{p}": float(np.percentile(drawdown, p)) for p in PERCENTILES},
        "probability_of_loss": loss,
        "probability_of_loss_se": float(np.sqrt(loss * (1 - loss) / n)),
        "probability_of_drawdown": deep,
        "probability_of_drawdown_se": float(np.sqrt(deep * (1 - deep) / n)),
        "horizon_var_95": float(-cut),
        "horizon_cvar_95": float(-total[total <= cut].mean()),
    }


def simulate_returns(returns: np.ndarray, ppy: float, cfg: MonteCarloConfig) -> dict[str, Any]:
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 30:
        raise ConfigError("the simulation needs at least 30 historical returns")
    if (r <= -1).any():
        raise ConfigError("the history contains a total loss, so it cannot be compounded")
    points = np.unique(np.linspace(0, cfg.horizon, min(cfg.horizon, 120) + 1).round().astype(int))
    fit = (
        fit_student_t(r)
        if "parametric" in cfg.methods and cfg.distribution == "student_t"
        else None
    )
    mean = r.mean()
    results: list[dict[str, Any]] = []
    for s_index, scenario in enumerate(cfg.scenarios):
        adjusted = mean + scenario.drift_shift / ppy + (r - mean) * scenario.volatility_multiplier
        for method in cfg.methods:
            if method == "historical" and len(r) < cfg.horizon:
                results.append(
                    {
                        "method": method,
                        "scenario": scenario.name,
                        "error": f"needs {cfg.horizon} returns and the history has {len(r)}",
                    }
                )
                continue
            # One independent stream per method and scenario: adding a method does not change the others.
            rng = np.random.default_rng([cfg.seed, s_index, METHODS.index(method)])
            terminal, drawdown, fans = [], [], []
            done = 0
            size = max(1, min(cfg.paths, _CHUNK_CELLS // cfg.horizon))
            while done < cfg.paths:
                count = min(size, cfg.paths - done)
                if method == "parametric":
                    base = draw(
                        r, method, count, cfg.horizon, rng, distribution=cfg.distribution, fit=fit
                    )
                    sim = (
                        mean
                        + scenario.drift_shift / ppy
                        + (base - mean) * scenario.volatility_multiplier
                    )
                else:
                    sim = draw(
                        adjusted, method, count, cfg.horizon, rng, block=min(cfg.block, len(r))
                    )
                growth = np.cumprod(np.maximum(1 + sim, 0.0), axis=1)
                wealth = np.concatenate([np.ones((count, 1)), growth], axis=1)
                peaks = np.maximum.accumulate(wealth, axis=1)
                drawdown.append((wealth / peaks - 1).min(axis=1))
                terminal.append(wealth[:, -1] * cfg.initial_capital)
                fans.append((wealth[:, points] * cfg.initial_capital).astype(np.float32))
                done += count
            end, dd, fan = np.concatenate(terminal), np.concatenate(drawdown), np.concatenate(fans)
            counts, edges = np.histogram(
                end, bins=60, range=tuple(np.quantile(end, [0.002, 0.998]))
            )
            dd_counts, dd_edges = np.histogram(
                dd, bins=50, range=(float(np.quantile(dd, 0.002)), 0.0)
            )
            results.append(
                {
                    "method": method,
                    "scenario": scenario.name,
                    **_summarise(end, dd, cfg),
                    "fan": {
                        f"p{p}": np.percentile(fan, p, axis=0).round(2).tolist()
                        for p in PERCENTILES
                    },
                    "sample_paths": fan[:25].round(2).tolist(),
                    "terminal_histogram": {"edges": edges.tolist(), "counts": counts.tolist()},
                    "drawdown_histogram": {
                        "edges": dd_edges.tolist(),
                        "counts": dd_counts.tolist(),
                    },
                }
            )
    independent = len(r) / cfg.horizon
    return {
        "steps": points.tolist(),
        "horizon": cfg.horizon,
        "paths": cfg.paths,
        "seed": cfg.seed,
        "history": len(r),
        "history_mean_annual": float(mean * ppy),
        "history_volatility_annual": float(r.std(ddof=1) * np.sqrt(ppy)),
        "student_t": {"df": fit[0], "loc": fit[1], "scale": fit[2]} if fit else None,
        "independent_windows": independent,
        "descriptions": {m: DESCRIPTIONS[m] for m in cfg.methods},
        "results": results,
        "assumptions": [
            "These are model outcomes, not forecasts: every method assumes that the future is drawn from the selected past.",
            "The average historical return drives the centre of every distribution, and it is the least reliable input.",
            f"The history holds {independent:.1f} non-overlapping windows of this horizon.",
        ],
    }
