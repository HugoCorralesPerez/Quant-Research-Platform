"""Turn stored experiments into report sections."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import numpy as np

from qrp.analytics.metrics import DEFINITIONS
from qrp.reporting.document import (
    Block,
    Bullets,
    Chart,
    Document,
    Figures,
    Note,
    Role,
    Section,
    Series,
    Table,
    Text,
    by_unit,
    num,
    pct,
)

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_GROUPS = {
    "return": "Return",
    "risk": "Risk",
    "ratio": "Risk-adjusted",
    "trades": "Trades",
    "relative": "Against the benchmark",
    "costs": "Costs",
}
_KPIS = ["total_return", "cagr", "volatility", "sharpe", "max_drawdown", "total_trades"]
_RESULT = dict[str, Any]


def _value(metrics: _RESULT, key: str) -> float | None:
    item = metrics.get(key)
    return None if item is None else cast("float | None", item["value"])


def objective_label(name: str) -> str:
    return {
        "sharpe": "Sharpe ratio",
        "cagr": "CAGR",
        "calmar": "Calmar ratio",
        "total_return": "total return",
    }[name]


def params_text(params: dict[str, Any]) -> str:
    return (
        ", ".join(
            f"{k}={v:g}" if isinstance(v, int | float) else f"{k}={v}" for k, v in params.items()
        )
        or "none"
    )


def metrics_table(metrics: _RESULT, benchmark: _RESULT, label: str) -> Table:
    rows: list[list[Any]] = []
    for key, d in DEFINITIONS.items():
        if key not in metrics:
            continue
        item = metrics[key]
        other = benchmark.get(key)
        flag = {"ok": "", "low_confidence": "low confidence", "undefined": "undefined"}[
            item["status"]
        ]
        note = f"{flag}: {item['note']}" if flag and item["note"] else flag
        rows.append(
            [
                _GROUPS.get(d.group, d.group),
                d.label,
                by_unit(item["value"], d.unit),
                by_unit(other["value"], d.unit) if other else "—",
                note,
            ]
        )
    return Table("Performance metrics", ["Group", "Metric", "Strategy", label, "Reliability"], rows)


def monthly_heatmap(calendar: _RESULT, prefix: str) -> Chart:
    years = sorted({m["year"] for m in calendar["monthly"]})
    cells: list[list[float | None]] = [[None] * 13 for _ in years]
    for m in calendar["monthly"]:
        cells[years.index(m["year"])][m["month"] - 1] = m["value"]
    for a in calendar["annual"]:
        cells[years.index(a["year"])][12] = a["value"]
    return Chart(
        f"{prefix}-monthly",
        "Monthly returns",
        "heatmap",
        x=[*_MONTHS, "Year"],
        y=[str(y) for y in years],
        cells=cells,
        unit="percent",
        diverging=True,
        height=max(180, 26 * len(years) + 70),
        note="The last column is the return of the calendar year. The first and last years may be partial.",
    )


def result_blocks(
    result: _RESULT,
    prefix: str,
    *,
    split: str | None = None,
    trades: bool = True,
    prices: bool = True,
) -> list[Block]:
    """Everything a single backtest result shows."""
    m, b, s = result["metrics"], result["benchmark_metrics"], result["series"]
    time, label = s["time"], result["benchmark_label"]
    figures = [
        (
            DEFINITIONS[k].label,
            by_unit(_value(m, k), DEFINITIONS[k].unit),
            f"{label}: {by_unit(_value(b, k), DEFINITIONS[k].unit)}" if k != "total_trades" else "",
        )
        for k in _KPIS
        if k in m
    ]
    blocks: list[Block] = [Figures(figures)]
    if prices:
        roles: list[Role] = ["accent2", "accent3", "accent4", "muted"]
        for item in result.get("prices", [])[:3]:
            lookup = dict(zip(time, item["close"], strict=True))
            markers = []
            for t in result["trades"]:
                if t["symbol"] != item["symbol"]:
                    continue
                for when, kind in ((t["entry_time"], "entry"), (t["exit_time"], "exit")):
                    if when in lookup:
                        markers.append({"x": when, "y": lookup[when], "kind": kind})
            blocks.append(
                Chart(
                    f"{prefix}-price-{item['symbol']}",
                    f"{item['symbol']}: price, strategy lines and fills",
                    "line",
                    x=time,
                    time=True,
                    unit="price",
                    split=split,
                    series=[
                        Series(item["symbol"], item["close"], "price"),
                        *[
                            Series(o["name"], o["values"], roles[min(i, 3)])
                            for i, o in enumerate(item["overlays"][:4])
                        ],
                    ],
                    markers=markers,
                    height=360,
                    note="Markers show the bar where the order was filled, not the bar that produced the signal.",
                )
            )
    blocks += [
        Chart(
            f"{prefix}-equity",
            "Equity, net of costs",
            "line",
            x=time,
            time=True,
            unit="currency",
            split=split,
            height=330,
            series=[
                Series(result["strategy"], s["equity"]),
                Series(label, s["benchmark"], "benchmark"),
                Series("Before costs", s["gross_equity"], "accent2", dashed=True),
            ],
            note="“Before costs” adds back the commissions and slippage paid. It is not a separate simulation.",
        ),
        Chart(
            f"{prefix}-drawdown",
            "Drawdown",
            "line",
            x=time,
            time=True,
            unit="percent",
            split=split,
            height=230,
            series=[
                Series(result["strategy"], s["drawdown"], area=True),
                Series(label, s["benchmark_drawdown"], "benchmark"),
            ],
        ),
        metrics_table(m, b, label),
        monthly_heatmap(result["calendar"], prefix),
        Chart(
            f"{prefix}-rolling",
            f"Rolling Sharpe ratio, {result['rolling_window']} bars",
            "line",
            x=time,
            time=True,
            split=split,
            height=230,
            series=[
                Series(result["strategy"], s["rolling_sharpe"]),
                Series(label, s["benchmark_rolling_sharpe"], "benchmark"),
            ],
            reference=[{"value": 0, "label": "0", "axis": "y"}],
        ),
        _histogram(
            f"{prefix}-returns",
            "Distribution of bar returns",
            result["returns_histogram"],
            "percent",
        ),
        Chart(
            f"{prefix}-exposure",
            "Net exposure over time",
            "line",
            x=time,
            time=True,
            unit="percent",
            height=170,
            series=[Series("Net exposure", s["exposure"], area=True)],
        ),
        Table(
            "Deepest drawdowns",
            ["Peak", "Trough", "Recovery", "Depth", "Bars"],
            [
                [
                    d["peak"][:10],
                    d["trough"][:10],
                    d["recovery"][:10] if d["recovery"] else "not recovered",
                    pct(d["depth"]),
                    d["bars"],
                ]
                for d in result["drawdowns"]
            ],
        ),
    ]
    if trades and result["trades"]:
        shown = result["trades"][-25:]
        rows = [
            [
                t["symbol"],
                t["direction"],
                t["entry_time"][:10],
                (t["exit_time"] or "open")[:10],
                num(t["entry_price"], 4),
                num(t["exit_price"], 4),
                num(t["net_pnl"]),
                pct(t["return"]),
                t["bars_held"],
                t["exit_reason"],
            ]
            for t in shown
        ]
        note = (
            f"Last {len(shown)} of {len(result['trades'])}. The full list is in the Excel and JSON exports."
            if len(result["trades"]) > 25
            else ""
        )
        closed = [t["return"] for t in result["trades"] if t["return"] is not None]
        if len(closed) >= 5:
            counts, edges = np.histogram(closed, bins=min(24, max(6, len(closed) // 3)))
            blocks.append(
                _histogram(
                    f"{prefix}-trades",
                    "Distribution of trade returns",
                    {"edges": edges.tolist(), "counts": counts.tolist()},
                    "percent",
                )
            )
        blocks.append(
            Table(
                "Trades",
                [
                    "Asset",
                    "Side",
                    "Entry",
                    "Exit",
                    "Entry price",
                    "Exit price",
                    "Net P&L",
                    "Return",
                    "Bars",
                    "Reason",
                ],
                rows,
                note,
            )
        )
    return blocks


def _histogram(id_: str, title: str, h: _RESULT, unit: str, note: str = "") -> Chart:
    return Chart(
        id_,
        title,
        "histogram",
        x=h["edges"],
        series=[Series("Count", h["counts"])],
        unit=cast("Any", unit),
        height=230,
        note=note,
    )


def _sweep_blocks(r: _RESULT, prefix: str) -> list[Block]:
    out: list[Block] = []
    robust, best = r["robustness"], r["best"]
    if r["heatmap"]:
        h = r["heatmap"]
        out.append(
            Chart(
                f"{prefix}-map",
                f"In-sample {objective_label(r['objective'])} by parameters",
                "heatmap",
                x=[f"{v:g}" for v in h["x"]],
                y=[f"{v:g}" for v in h["y"]],
                cells=h["values"],
                x_label=h["x_name"],
                y_label=h["y_name"],
                height=max(240, 34 * len(h["y"]) + 80),
                diverging=True,
                note="Empty cells are invalid combinations. A broad area of similar values is more credible than one isolated peak.",
            )
        )
    pbo = robust["pbo"]
    out.append(
        Table(
            "How fragile is the best cell?",
            ["Measure", "Value", "Reading"],
            [
                [
                    "Combinations tried",
                    robust["combinations"],
                    "More trials make a lucky winner more likely",
                ],
                [
                    "Best cell",
                    f"{params_text(best['params'])} → {num(robust['best'], 3)}",
                    "Chosen after seeing the results",
                ],
                [
                    "Mean of neighbouring cells",
                    num(robust["neighbour_mean"], 3),
                    "Close to the best means a plateau",
                ],
                ["Median of the grid", num(robust["median"], 3), "What an average choice obtained"],
                ["Cells above the benchmark", pct(robust["share_above_benchmark"], 0), ""],
                [
                    "Best Sharpe expected by luck",
                    num(robust["expected_best_by_luck"], 3),
                    "Highest of as many strategies without skill",
                ],
                [
                    "Deflated Sharpe ratio",
                    pct(robust["deflated_sharpe"], 1),
                    "Probability that the best cell has a true Sharpe above that level",
                ],
                [
                    "Probability of backtest overfitting",
                    pct(pbo["pbo"], 1) if pbo else "—",
                    "Share of splits where the winner lands in the worse half",
                ],
            ],
        )
    )
    return out


def _backtest(r: _RESULT, prefix: str) -> list[Block]:
    return result_blocks(r, prefix)


def _sweep(r: _RESULT, prefix: str) -> list[Block]:
    return [
        Text(f"Period {r['start'][:10]} to {r['end'][:10]}, in-sample."),
        *_sweep_blocks(r, prefix),
    ]


def _holdout(r: _RESULT, prefix: str) -> list[Block]:
    ins, oos, declared = r["in_sample"], r["out_of_sample"], r["declared_out_of_sample"]
    keys = ["cagr", "volatility", "sharpe", "max_drawdown", "total_trades"]
    chosen = params_text(r["selected_params"])

    def row(name: str, source: Callable[[str], float | None]) -> list[Any]:
        return [name, *[by_unit(source(k), DEFINITIONS[k].unit) for k in keys]]

    best = ins["best"]
    table = Table(
        "In-sample against out-of-sample",
        ["Configuration", *[DEFINITIONS[k].label for k in keys]],
        [
            row(
                f"Selected ({chosen}), in-sample",
                lambda k: best["trades" if k == "total_trades" else k],
            ),
            row(f"Selected ({chosen}), out-of-sample", lambda k: _value(oos["metrics"], k)),
            row("Declared parameters, in-sample", lambda k: _value(r["declared_in_sample"], k)),
            row("Declared parameters, out-of-sample", lambda k: _value(declared["metrics"], k)),
            row("Benchmark, in-sample", lambda k: _value(r["benchmark_in_sample"], k)),
            row("Benchmark, out-of-sample", lambda k: _value(oos["benchmark_metrics"], k)),
        ],
        "Selected parameters maximise the objective before the split. Declared parameters were fixed beforehand.",
    )
    ranks = r["rank_persistence"]
    points = [
        p for p in ranks["points"] if p["in_sample"] is not None and p["out_of_sample"] is not None
    ]
    corr = ranks["rank_correlation"]
    blocks: list[Block] = [
        Text(
            f"Parameters are chosen with data before {r['split']} and evaluated afterwards ({oos['start'][:10]} to {oos['end'][:10]})."
        ),
        *_sweep_blocks(ins, f"{prefix}-is"),
        table,
        Chart(
            f"{prefix}-rank",
            "Do good parameters stay good?",
            "scatter",
            x=[p["in_sample"] for p in points],
            series=[Series("Parameter combination", [p["out_of_sample"] for p in points])],
            x_label=f"In-sample {objective_label(ins['objective'])}",
            y_label=f"Out-of-sample {objective_label(ins['objective'])}",
            height=300,
            note=f"Rank correlation {num(corr)}. A value near zero or below means that in-sample ranking says little about what follows."
            if corr is not None
            else "",
        ),
        Text("Out-of-sample result of the declared parameters:"),
        *result_blocks(declared, f"{prefix}-oos", trades=False, prices=False)[:4],
    ]
    return blocks


def _walk_forward(r: _RESULT, prefix: str) -> list[Block]:
    obj = r["objective"]
    rows = [
        [
            f["train_start"][:10],
            f["test_start"][:10],
            f["test_end"][:10],
            params_text(f["params"]),
            num(f["in_sample"][obj], 3),
            num(f["out_of_sample"][obj], 3),
            num(f["median_out_of_sample"], 3),
        ]
        for f in r["folds"]
    ]
    summary = (
        f"Average {objective_label(obj)}: {num(r['mean_in_sample'], 3)} in training and {num(r['mean_out_of_sample'], 3)} in the following test window. "
        f"{r['distinct_choices']} different parameter sets were chosen in {len(rows)} folds."
    )
    return [
        Text(
            f"Each fold ({r['mode']} window) chooses parameters on past data and trades the next window with them. {summary}"
        ),
        *result_blocks(r["result"], prefix, trades=False, prices=False)[:4],
        Table(
            "Folds",
            [
                "Train from",
                "Test from",
                "Test to",
                "Chosen parameters",
                "Train",
                "Test",
                "Median of grid in test",
            ],
            rows,
        ),
    ]


def _robustness(r: _RESULT, prefix: str) -> list[Block]:
    blocks: list[Block] = [
        Table(
            "Costs",
            ["Cost multiple", "CAGR", "Sharpe", "Max drawdown"],
            [
                [
                    f"× {c['multiplier']:g}",
                    pct(c["cagr"]),
                    num(c["sharpe"], 3),
                    pct(c["max_drawdown"]),
                ]
                for c in r["costs"]
            ],
        ),
        Table(
            "Late execution",
            ["Extra delay", "CAGR", "Sharpe", "Max drawdown"],
            [
                [f"{d['bars']} bars", pct(d["cagr"]), num(d["sharpe"], 3), pct(d["max_drawdown"])]
                for d in r["delays"]
            ],
        ),
        Table(
            "Stability over time",
            ["From", "To", "Return", "Benchmark return", "Sharpe", "Benchmark Sharpe"],
            [
                [
                    p["start"][:10],
                    p["end"][:10],
                    pct(p["return"]),
                    pct(p["benchmark_return"]),
                    num(p["sharpe"], 3),
                    num(p["benchmark_sharpe"], 3),
                ]
                for p in r["periods"]
            ],
        ),
    ]
    if r["best_trades_removed"]:
        blocks.append(
            Table(
                "Dependence on a few trades",
                ["Best trades removed", "Net profit"],
                [[c["removed"], num(c["net_profit"])] for c in r["best_trades_removed"]],
            )
        )
    if r["noise"]:
        n = r["noise"]
        blocks.append(
            Text(
                f"With random errors of {pct(n['scale'], 0)} of one-bar volatility added to the prices that generate the signals, the Sharpe ratio ranges from {num(n['p5'], 3)} to {num(n['p95'], 3)} (5th to 95th percentile of {n['draws']} draws)."
            )
        )
    d = r["sharpe_difference"]
    if d:
        blocks.append(
            Text(
                f"Sharpe ratio minus that of the benchmark: {num(d['difference'], 3)}, with a 95 % confidence interval from {num(d['ci_low'], 3)} to {num(d['ci_high'], 3)} (paired block bootstrap, {d['draws']} draws)."
            )
        )
    t = r["random_timing"]
    if t:
        counts, edges = np.histogram(t["values"], bins=24)
        blocks.append(
            Chart(
                f"{prefix}-random",
                "Sharpe ratio of random timing with the same exposure",
                "histogram",
                x=edges.tolist(),
                series=[Series("Random strategies", counts.tolist(), "benchmark")],
                reference=[
                    {
                        "value": t["strategy"],
                        "label": f"Strategy {num(t['strategy'], 3)}",
                        "axis": "x",
                    }
                ],
                height=240,
                note=f"{t['draws']} random strategies invested {pct(t['exposure'], 0)} of the time, {t['mean_holding']} bars per trade on average. Share at least as good as the strategy: p = {num(t['p_value'], 3)}.",
            )
        )
    return blocks


def _portfolio(r: _RESULT, prefix: str) -> list[Block]:
    good = {k: v for k, v in r["results"].items() if "metrics" in v}
    roles: list[Role] = ["benchmark", "strategy", "accent2", "accent3", "accent4", "muted"]
    keys = ["cagr", "volatility", "sharpe", "max_drawdown", "turnover", "total_commission"]
    names = {k: k.replace("_", " ").capitalize() for k in good}
    return [
        Text(
            f"{', '.join(r['symbols'])}. Weights re-estimated on {r['rebalances']} dates using past data only."
        ),
        Chart(
            f"{prefix}-equity",
            "Equity by method",
            "line",
            x=r["time"],
            time=True,
            unit="currency",
            height=340,
            series=[
                Series(names[k], v["equity"], roles[i % 6])
                for i, (k, v) in enumerate(list(good.items())[:6])
            ],
        ),
        Table(
            "Methods compared",
            ["Method", *[DEFINITIONS[k].label for k in keys if k in DEFINITIONS]],
            [
                [
                    names[k],
                    *[
                        by_unit(_value(v["metrics"], m), DEFINITIONS[m].unit)
                        for m in keys
                        if m in DEFINITIONS
                    ],
                ]
                for k, v in good.items()
            ],
        ),
    ]


def _risk(r: _RESULT, prefix: str) -> list[Block]:
    return [
        Figures(
            [
                ("Annual volatility", pct(r["volatility"]), ""),
                ("Maximum drawdown", pct(r["max_drawdown"]), ""),
                ("One-period VaR 95 %", pct(r["var"][0]["historical_var"]), "historical"),
            ]
        ),
        Table(
            "Limits",
            ["Limit", "Measured", "Limit", "Usage", "Status"],
            [
                [
                    a["label"],
                    num(a["value"], 3),
                    num(a["limit"], 3),
                    pct(a["usage"], 0),
                    a["status"],
                ]
                for a in r["alerts"]
            ],
        ),
        Table(
            "Contribution to risk",
            ["Asset", *[k.replace("_", " ") for k in r["decomposition"][0] if k != "symbol"]],
            [
                [d["symbol"], *[num(v, 4) for k, v in d.items() if k != "symbol"]]
                for d in r["decomposition"]
            ],
        ),
        Chart(
            f"{prefix}-corr",
            "Correlation",
            "heatmap",
            x=r["symbols"],
            y=r["symbols"],
            cells=r["correlation"],
            diverging=True,
            height=max(220, 40 * len(r["symbols"]) + 60),
        ),
        Chart(
            f"{prefix}-dd",
            "Drawdown at constant weights",
            "line",
            x=r["series"]["time"],
            time=True,
            unit="percent",
            series=[Series("Portfolio", r["series"]["drawdown"], area=True)],
            height=230,
        ),
    ]


def _monte_carlo(r: _RESULT, prefix: str) -> list[Block]:
    ok = [x for x in r["results"] if "error" not in x]
    rows = [
        [
            x["method"].replace("_", " "),
            x["scenario"],
            pct(x["total_return"]["p5"]),
            pct(x["total_return"]["p50"]),
            pct(x["total_return"]["p95"]),
            pct(x["probability_of_loss"], 1),
            pct(x["max_drawdown"]["p50"]),
        ]
        for x in ok
    ]
    blocks: list[Block] = [
        Text(
            f"{r['paths']:,} paths of {r['horizon']} bars per method, seed {r['seed']}, drawn from {r['history']:,} past returns."
        ),
        Table(
            "Outcomes",
            [
                "Method",
                "Scenario",
                "Return p5",
                "Median",
                "Return p95",
                "Probability of loss",
                "Median max drawdown",
            ],
            rows,
        ),
    ]
    for x in ok[:2]:
        blocks.append(
            Chart(
                f"{prefix}-fan-{x['method']}",
                f"Range of outcomes: {x['method'].replace('_', ' ')}",
                "fan",
                x=r["steps"],
                unit="currency",
                x_label="Bars ahead",
                series=[Series(k, v, "strategy") for k, v in x["fan"].items()],
                height=280,
            )
        )
    return blocks


def _ml(r: _RESULT, prefix: str) -> list[Block]:
    metric = r["primary_metric"]
    names = list(r["validation"])
    keys = list(r["test"][r["selected"]])
    sig = r["significance"]
    verdict = {
        "better": "beats",
        "worse": "is worse than",
        "unclear": "is not clearly better or worse than",
    }[sig["verdict"]]
    p_value = "—" if sig["p_value"] is None else num(sig["p_value"], 3)
    blocks: list[Block] = [
        Text(
            f"Target: {r['task']} over the next {r['horizon']} bars of {r['symbol']}. {r['selected'].replace('_', ' ').capitalize()} was chosen on validation data. On the untouched test period it {verdict} the best simple baseline ({r['reference'].replace('_', ' ')}; Diebold–Mariano p = {p_value})."
        ),
        Table(
            f"Validation {metric} by fold (lower is better)",
            ["Model", *[f"Fold {i + 1}" for i in range(len(r["plan"]["folds"]))], "Mean"],
            [
                [
                    n.replace("_", " "),
                    *[num(v, 4) for v in r["validation"][n]["folds"]],
                    num(r["validation"][n]["summary"][metric]["mean"], 4),
                ]
                for n in names
            ],
        ),
        Table(
            "Test period",
            ["Model", *[k.replace("_", " ") for k in keys]],
            [
                [n.replace("_", " "), *[num(r["test"][n].get(k), 4) for k in keys]]
                for n in r["test"]
            ],
        ),
        Table(
            "Permutation importance on the test period",
            ["Feature", "Loss increase", "Standard deviation"],
            [[i["feature"], num(i["mean"], 5), num(i["std"], 5)] for i in r["importance"]],
        ),
    ]
    if r["trading"]:
        blocks += [
            Text(
                "Trading the predictions, with costs. This is a separate question from predictive accuracy:"
            ),
            *result_blocks(r["trading"], prefix, trades=False, prices=False)[:4],
        ]
    return blocks


_BUILDERS: dict[str, Callable[[_RESULT, str], list[Block]]] = {
    "backtest": _backtest,
    "sweep": _sweep,
    "holdout": _holdout,
    "walk_forward": _walk_forward,
    "robustness": _robustness,
    "portfolio": _portfolio,
    "risk": _risk,
    "monte_carlo": _monte_carlo,
    "ml": _ml,
}
_SECTIONS = [
    ("objective", "Objective"),
    ("hypothesis", "Hypothesis"),
    ("methodology", "Methodology"),
    ("dataset", "Dataset"),
    ("variables", "Variables"),
]


def data_section(experiments: list[_RESULT], datasets: dict[int, _RESULT]) -> Section:
    seen: dict[str, _RESULT] = {}
    for e in experiments:
        for d in e["data"]:
            seen[d["content_hash"]] = d
    rows, blocks = [], cast("list[Block]", [])
    limits: list[str] = []
    issues: list[list[Any]] = []
    for d in seen.values():
        info = datasets.get(d["version_id"], {})
        rows.append(
            [
                d["symbol"],
                d["source"],
                d["origin"],
                d["frequency"],
                d["currency"],
                f"{d['start'][:10]} to {d['end'][:10]}",
                f"{d['rows']:,}",
                d["content_hash"][:12],
            ]
        )
        limits += [f"{d['symbol']}: {x}" for x in info.get("limitations", [])]
        quality = info.get("quality", {})
        issues += [
            [d["symbol"], i["severity"], i["code"].replace("_", " "), i["message"]]
            for i in quality.get("issues", [])
        ]
        if info.get("attribution"):
            limits.append(f"{d['symbol']}: {info['attribution']}")
    blocks.append(
        Table(
            "Datasets",
            ["Asset", "Source", "Origin", "Frequency", "Currency", "Period", "Bars", "SHA-256"],
            rows,
            "The hash identifies the exact data used.",
        )
    )
    if any(d["origin"] == "synthetic" for d in seen.values()):
        blocks.append(
            Note(
                "This report uses synthetic data generated by a model. It says nothing about any real market.",
                "warning",
            )
        )
    blocks.append(
        Table("Quality findings", ["Asset", "Severity", "Check", "Detail"], issues)
        if issues
        else Text("The automatic quality checks found no issues.")
    )
    if limits:
        blocks.append(Bullets(list(dict.fromkeys(limits))))
    return Section("Data and provenance", blocks)


def config_table(e: _RESULT) -> Table:
    rows = [
        [
            k.replace("_", " "),
            params_text(v)
            if isinstance(v, dict)
            else f"{v:,g}"
            if isinstance(v, int | float)
            else v,
        ]
        for k, v in e["summary"].items()
        if v is not None
    ]
    config = e["config"].get("backtest", e["config"])
    for group in ("costs", "sizing", "risk"):
        if isinstance(config.get(group), dict):
            rows.append(
                [
                    group,
                    params_text(
                        {k: v for k, v in config[group].items() if v not in (None, 0, False)}
                    ),
                ]
            )
    return Table("Configuration", ["Setting", "Value"], rows)


def build_document(
    title: str,
    created_at: str,
    experiments: list[_RESULT],
    datasets: dict[int, _RESULT],
    investigation: _RESULT | None = None,
) -> Document:
    sections: list[Section] = []
    text = (investigation or {}).get("sections", {})
    outline: list[Block] = []
    for key, label in _SECTIONS:
        if text.get(key):
            outline += [Note(f"{label}. {text[key]}")]
    if not outline and experiments[0]["hypothesis"]:
        outline.append(Note(f"Hypothesis. {experiments[0]['hypothesis']}"))
    if text.get("results") or text.get("conclusions"):
        sections.append(
            Section("Summary", [Text(text[k]) for k in ("results", "conclusions") if text.get(k)])
        )
    if outline:
        sections.append(Section("Question and method", outline))
    sections.append(data_section(experiments, datasets))
    assumptions: list[str] = []
    for n, e in enumerate(experiments, 1):
        blocks: list[Block] = [config_table(e), *_BUILDERS[e["kind"]](e["result"], f"e{n}")]
        sections.append(Section(f"{e['kind_label']}: {e['name']}", blocks))
        r = e["result"]
        warnings = (
            r.get("warnings")
            or r.get("in_sample", {}).get("warnings")
            or r.get("result", {}).get("warnings")
            or []
        )
        assumptions += [*r.get("assumptions", []), *warnings]
    general = [
        "Signals use data up to the close of each bar; orders fill later, at the configured moment and with the configured costs.",
        "Market impact, partial fills, taxes and changes in liquidity are not modelled.",
        "Testing several ideas on the same history makes it likely that one looks good by chance.",
    ]
    extra = [text["limitations"]] if text.get("limitations") else []
    sections.append(
        Section(
            "Assumptions and limitations",
            [Bullets(list(dict.fromkeys([*extra, *assumptions, *general])))],
        )
    )
    records = Table(
        "Experiment records",
        ["Experiment", "Configuration hash", "Result hash", "Seed", "Code"],
        [
            [
                f"#{e['id']} {e['name']}",
                e["config_hash"][:16],
                e["result_hash"][:16],
                e["seed"] if e["seed"] is not None else "—",
                f"{e['code_version'].get('package')} @ {(e['code_version'].get('commit') or 'no commit')[:10]}{' + local changes' if e['code_version'].get('dirty') else ''}",
            ]
            for e in experiments
        ],
    )
    sections.append(
        Section(
            "Reproducibility",
            [
                Text(
                    "Run any experiment again with “qrp reproduce <id>”. The result must give the same hash."
                ),
                records,
            ],
        )
    )
    env = experiments[0]["environment"]
    origins = {d["origin"] for e in experiments for d in e["data"]}
    symbols = list(dict.fromkeys(d["symbol"] for e in experiments for d in e["data"]))
    return Document(
        title,
        ", ".join(symbols),
        created_at,
        sections,
        [(k, str(v)) for k, v in env.items()],
        synthetic="synthetic" in origins,
    )
