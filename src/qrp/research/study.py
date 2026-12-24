"""A complete evaluation of one strategy, from hypothesis to report.

The decision rule is fixed in the configuration step, before any result exists, and the conclusion
is written by applying it. Every step uses the same modules as the rest of the platform.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from qrp.analytics.metrics import value_of
from qrp.backtest.config import BacktestConfig
from qrp.data.catalog import Catalog
from qrp.experiments.tracking import ExperimentStore
from qrp.reporting.document import num, p_value, pct
from qrp.reporting.service import ReportService
from qrp.research.investigations import InvestigationService
from qrp.validation.sweep import Objective


class StudyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=160)
    objective: str = ""
    hypothesis: str = Field(min_length=10)
    variables: str = ""
    limitations: str = ""
    backtest: BacktestConfig
    grid: dict[str, list[float]] = Field(min_length=1, max_length=4)
    metric: Objective = "sharpe"
    split: str
    train_bars: int = Field(1280, ge=60)
    test_bars: int = Field(256, ge=10)
    stress_multiple: float = Field(
        5.0, gt=1, le=20, description="Cost multiple that the strategy must survive"
    )
    seed: int = 11
    tags: list[str] = Field(default_factory=list)


def _methodology(cfg: StudyConfig) -> str:
    c = cfg.backtest.costs
    size = 1
    for values in cfg.grid.values():
        size *= len(values)
    return (
        f"1. The strategy runs with parameters declared in advance on the whole period, against Buy and Hold, with {c.commission_bps:g} bp of commission "
        f"and {c.slippage_bps:g} bp of slippage per trade. "
        f"2. A grid of {size} parameter combinations is evaluated only before {cfg.split}; the best one and the declared one are then measured after that date. "
        f"3. A walk-forward test re-selects parameters every {cfg.test_bars} bars using the previous {cfg.train_bars}. "
        f"4. Stress tests cover costs, late execution, noise and random timing. "
        f"Decision rule, fixed before running: the hypothesis is supported only if all five criteria hold. "
        f"(a) Out of sample, the declared parameters have a higher Sharpe ratio than Buy and Hold. "
        f"(b) The 95 % confidence interval of the Sharpe difference over the whole period excludes zero. "
        f"(c) Fewer than 5 % of random strategies with the same exposure do as well. "
        f"(d) The walk-forward Sharpe ratio exceeds that of Buy and Hold on the same dates. "
        f"(e) The compound return stays positive at {cfg.stress_multiple:g} times the costs."
    )


def judge(
    cfg: StudyConfig, holdout: dict[str, Any], walk: dict[str, Any], robust: dict[str, Any]
) -> list[dict[str, Any]]:
    """Apply the decision rule. An undefined measurement counts as not met."""
    oos = holdout["declared_out_of_sample"]
    a, a_ref = value_of(oos["metrics"], "sharpe"), value_of(oos["benchmark_metrics"], "sharpe")
    w, w_ref = (
        value_of(walk["result"]["metrics"], "sharpe"),
        value_of(walk["result"]["benchmark_metrics"], "sharpe"),
    )
    diff, timing = robust["sharpe_difference"], robust["random_timing"]
    stressed = next(
        (c["cagr"] for c in robust["costs"] if c["multiplier"] == cfg.stress_multiple), None
    )
    return [
        {
            "id": "a",
            "label": "Out-of-sample Sharpe above Buy and Hold",
            "met": a is not None and a_ref is not None and a > a_ref,
            "detail": f"{num(a, 4)} against {num(a_ref, 4)}",
        },
        {
            "id": "b",
            "label": "Sharpe difference distinguishable from zero",
            "met": diff is not None and diff["ci_low"] > 0,
            "detail": f"difference {num(diff['difference'], 3)}, 95 % interval {num(diff['ci_low'], 3)} to {num(diff['ci_high'], 3)}"
            if diff
            else "undefined",
        },
        {
            "id": "c",
            "label": "Better than random timing",
            "met": timing is not None and timing["p_value"] < 0.05,
            "detail": f"p-value {p_value(timing['p_value'])}" if timing else "undefined",
        },
        {
            "id": "d",
            "label": "Walk-forward Sharpe above Buy and Hold",
            "met": w is not None and w_ref is not None and w > w_ref,
            "detail": f"{num(w, 4)} against {num(w_ref, 4)}",
        },
        {
            "id": "e",
            "label": f"Positive return at {cfg.stress_multiple:g} times the costs",
            "met": stressed is not None and stressed > 0,
            "detail": f"{pct(stressed)} a year",
        },
    ]


def _conclusion(criteria: list[dict[str, Any]]) -> tuple[str, str]:
    met = sum(c["met"] for c in criteria)
    verdict = "supported" if met == len(criteria) else "not supported"
    lines = "; ".join(
        f"({c['id']}) {c['label']}: {'met' if c['met'] else 'not met'} ({c['detail']})"
        for c in criteria
    )
    tail = (
        "The evidence is consistent with the hypothesis on this dataset. It still comes from one asset and one history, and it does not predict future results."
        if verdict == "supported"
        else "The data do not show a timing ability that can be told apart from chance. This does not prove that none exists, only that this test did not find it."
    )
    return (
        verdict,
        f"The hypothesis is {verdict}: {met} of {len(criteria)} criteria hold. {lines}. {tail}",
    )


def run_study(
    catalog: Catalog,
    store: ExperimentStore,
    investigations: InvestigationService,
    reports: ReportService,
    cfg: StudyConfig,
    progress: Callable[[str], None] = lambda _: None,
) -> dict[str, Any]:
    ids = cfg.backtest.datasets
    symbols = [catalog.describe(i) for i in ids]
    progress("Recording the hypothesis and the decision rule")
    item = investigations.create(
        title=cfg.title,
        status="running",
        dataset_version_ids=ids,
        sections={
            "objective": cfg.objective,
            "hypothesis": cfg.hypothesis,
            "methodology": _methodology(cfg),
            "variables": cfg.variables,
            "limitations": cfg.limitations,
            "dataset": "; ".join(
                f"{d['symbol']} from {d['source']}, {d['start'][:10]} to {d['end'][:10]}, version {d['version']} ({d['content_hash'][:12]})"
                for d in symbols
            ),
        },
    )
    common: dict[str, Any] = {
        "hypothesis": cfg.hypothesis,
        "tags": [*cfg.tags, "study"],
        "investigation_id": item["id"],
    }
    bt = cfg.backtest.model_dump(mode="json")
    grid = {"backtest": bt, "grid": cfg.grid, "objective": cfg.metric}
    progress("Backtesting the declared parameters against Buy and Hold")
    full = store.save("backtest", bt, name="Declared parameters, whole period", **common)
    progress("Parameter sensitivity before the split, evaluation after it")
    holdout = store.save(
        "holdout",
        {**grid, "split": cfg.split},
        name=f"Selection before {cfg.split}, test after",
        **common,
    )
    progress("Walk-forward optimisation")
    walk = store.save(
        "walk_forward",
        {**grid, "train_bars": cfg.train_bars, "test_bars": cfg.test_bars},
        name="Parameters re-selected over time",
        **common,
    )
    progress("Costs, delays, noise and random timing")
    multiples = sorted({0.0, 1.0, 2.0, cfg.stress_multiple, 10.0})
    robust = store.save(
        "robustness",
        {"backtest": bt, "cost_multipliers": multiples, "seed": cfg.seed},
        name="Stress tests of the declared parameters",
        **common,
    )

    criteria = judge(cfg, holdout["result"], walk["result"], robust["result"])
    verdict, conclusion = _conclusion(criteria)
    m, b = full["result"]["metrics"], full["result"]["benchmark_metrics"]
    results = (
        f"Over the whole period the strategy returned {pct(value_of(m, 'cagr'))} a year with a Sharpe ratio of {num(value_of(m, 'sharpe'))} and a maximum drawdown of {pct(value_of(m, 'max_drawdown'))}. "
        f"Buy and Hold returned {pct(value_of(b, 'cagr'))} a year, with {num(value_of(b, 'sharpe'))} and {pct(value_of(b, 'max_drawdown'))}."
    )
    investigations.update(
        item["id"],
        status="concluded" if verdict == "supported" else "rejected",
        sections={"results": results, "conclusions": conclusion},
    )
    progress("Writing the report")
    experiments = [full["id"], holdout["id"], walk["id"], robust["id"]]
    report = reports.create(cfg.title, experiments, investigation_id=item["id"])
    return {
        "investigation_id": item["id"],
        "experiment_ids": experiments,
        "report_id": report["id"],
        "verdict": verdict,
        "criteria": criteria,
        "results": results,
        "conclusion": conclusion,
    }
