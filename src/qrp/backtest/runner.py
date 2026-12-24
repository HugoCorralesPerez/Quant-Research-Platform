"""Run a backtest from its configuration: load, check, signal, simulate, measure."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, cast

import numpy as np
import pandas as pd

from qrp.analytics.metrics import (
    calendar_returns,
    compute_metrics,
    drawdown_series,
    drawdown_table,
    rolling_sharpe,
    simple_returns,
)
from qrp.backtest.config import BacktestConfig, Execution, RiskRules, Sizing
from qrp.backtest.engine import Engine, EngineResult, Panel
from qrp.core.errors import ConfigError, QualityGateError
from qrp.core.types import AssetClass, Bars, PriceBasis, to_utc
from qrp.data.catalog import Catalog
from qrp.data.quality import QualityReport, assess
from qrp.data.resample import resample
from qrp.strategies.registry import (
    StrategyRef,
    generate_targets,
    strategy_overlays,
    strategy_warmup,
)


@dataclass
class MarketData:
    """Bars loaded for a run, before slicing. Bars earlier than the start serve as warm-up."""

    bars: list[Bars]
    quality: list[QualityReport]
    warnings: list[str] = field(default_factory=list)


@dataclass
class BacktestResult:
    config: BacktestConfig
    engine: EngineResult
    benchmark: EngineResult
    benchmark_label: str
    ppy: float
    metrics: dict[str, dict[str, Any]]
    benchmark_metrics: dict[str, dict[str, Any]]
    targets: pd.DataFrame
    market: MarketData
    warnings: list[str]

    @property
    def returns(self) -> np.ndarray:
        return simple_returns(self.engine.equity)

    @property
    def benchmark_returns(self) -> np.ndarray:
        return simple_returns(self.benchmark.equity)


# -- data --------------------------------------------------------------------------------------------


def load_market(catalog: Catalog, config: BacktestConfig) -> MarketData:
    """Load the datasets and apply the quality and price-basis policies."""
    ids = [*config.datasets]
    if config.benchmark is not None and config.benchmark not in ids:
        ids.append(config.benchmark)
    out: list[Bars] = []
    reports: list[QualityReport] = []
    warnings: list[str] = []
    for version_id in ids:
        bars = catalog.load(version_id)
        if config.use_adjusted and "adj_close" in bars.frame:
            bars = bars.adjusted()
        report = assess(bars.slice(config.start, config.end))
        blocking = [f"{i.code}: {i.message}" for i in report.blocking]
        for issue in cast("list[dict[str, Any]]", bars.meta.get("import_issues", [])):
            if issue["severity"] == "critical":
                blocking.append(f"{issue['code']}: {issue['message']}")
        if blocking:
            text = f"{bars.symbol} fails the quality gate. " + "; ".join(blocking)
            if not config.allow_failed_quality:
                raise QualityGateError(text)
            warnings.append(f"QUALITY OVERRIDE. {text}")
        if config.frequency is not None:
            bars = resample(bars, config.frequency)
        out.append(bars)
        reports.append(report)
    if len({b.frequency for b in out}) > 1:
        raise ConfigError("all datasets must have the same frequency; choose one to resample to")
    if len({b.currency for b in out}) > 1:
        raise ConfigError(
            f"the datasets use different currencies ({', '.join(sorted({b.currency for b in out}))}); "
            "convert them to one currency first"
        )
    bases = {b.price_basis for b in out if b.price_basis is not PriceBasis.NOT_APPLICABLE}
    if len(bases) > 1:
        text = f"adjusted and unadjusted prices are mixed ({', '.join(sorted(bases))})"
        if not config.allow_mixed_basis:
            raise ConfigError(f"{text}; set allow_mixed_basis to accept it")
        warnings.append(f"PRICE BASIS OVERRIDE. {text}")
    warnings += _universe_warnings(out)
    return MarketData(out, reports, warnings)


def _universe_warnings(bars: list[Bars]) -> list[str]:
    notes: list[str] = []
    origins = {b.origin.value for b in bars}
    if "synthetic" in origins:
        notes.append(
            "Synthetic data: the results describe a random model, not a market."
            if origins == {"synthetic"}
            else "Real and synthetic series are combined in this run."
        )
    stocks = [
        b
        for b in bars
        if b.asset_class in {AssetClass.EQUITY, AssetClass.ETF} and b.origin.value != "synthetic"
    ]
    if stocks:
        notes.append(
            "Survivorship bias cannot be ruled out: the files do not say how these assets were selected"
            + (
                ", and every one of them trades until the last date."
                if len(stocks) > 1 and len({b.index[-1] for b in stocks}) == 1
                else "."
            )
        )
    unknown = [b.symbol for b in stocks if b.price_basis is PriceBasis.UNKNOWN]
    raw = [b.symbol for b in bars if b.price_basis in {PriceBasis.RAW, PriceBasis.SPLIT_ADJUSTED}]
    currencies = [b.symbol for b in bars if b.asset_class is AssetClass.FX]
    for symbols, text in (
        (unknown, "it is not known whether prices are adjusted for splits and dividends"),
        (raw, "prices exclude dividends, which understates long returns"),
        (currencies, "spot rates exclude the interest-rate differential (carry)"),
    ):
        if symbols:
            notes.append(f"{', '.join(symbols)}: {text}.")
    return notes


def build_panel(bars: list[Bars], end: str | None = None) -> Panel:
    index = bars[0].index
    for b in bars[1:]:
        index = index.union(b.index)
    hi = to_utc(end, end_of_day=True)
    if hi is not None:
        index = index[index <= hi]
    index = pd.DatetimeIndex(index)
    arrays = {
        col: np.column_stack([b.frame[col].reindex(index).to_numpy(dtype=float) for b in bars])
        for col in ("open", "high", "low", "close")
    }
    return Panel(
        index=index,
        symbols=[b.symbol for b in bars],
        close_only=[b.close_only for b in bars],
        ppy=max(b.periods_per_year for b in bars),
        **arrays,
    )


# -- simulation --------------------------------------------------------------------------------------


def start_position(index: pd.DatetimeIndex, start: str | None) -> int:
    lo = to_utc(start)
    position = 0 if lo is None else int(index.searchsorted(lo))
    if len(index) - position < 3:
        raise ConfigError("the selected period has fewer than three bars")
    return position


def simulate(panel: Panel, targets: np.ndarray, config: BacktestConfig, start: int) -> EngineResult:
    return Engine(
        panel,
        targets,
        capital=config.initial_capital,
        execution=config.execution,
        costs=config.costs,
        sizing=config.sizing,
        risk=config.risk,
        start=start,
    ).run()


def strategy_targets(
    bars: list[Bars], ref: StrategyRef, index: pd.DatetimeIndex, end: str | None
) -> np.ndarray:
    """Targets on the panel index. Capital is split equally between the assets."""
    columns = [
        generate_targets(ref, b.slice(None, end)).reindex(index).to_numpy(dtype=float) for b in bars
    ]
    return np.column_stack(columns) / len(bars)


def run_benchmark(
    market: MarketData, config: BacktestConfig, index: pd.DatetimeIndex, start: int
) -> tuple[EngineResult, str]:
    """Buy and hold over the same dates, with the same costs and execution, and no risk rules."""
    n = len(config.datasets)
    if config.benchmark is None:
        bars, label = market.bars[:n], "Buy and Hold"
    else:
        position = (
            config.datasets.index(config.benchmark) if config.benchmark in config.datasets else n
        )
        bars = [market.bars[position]]
        label = f"Buy and Hold {bars[0].symbol}"
    panel = build_panel(bars, config.end)
    if not panel.index.equals(index):
        panel = _reindex(panel, index)
    targets = np.where(np.isfinite(panel.close), 1.0 / len(bars), np.nan)
    execution = config.execution
    if execution is Execution.NEXT_OPEN and any(panel.close_only):
        execution = Execution.NEXT_CLOSE
    clean = config.model_copy(
        update={"sizing": Sizing(), "risk": RiskRules(), "execution": execution}
    )
    return simulate(panel, targets, clean, start), label


def _reindex(panel: Panel, index: pd.DatetimeIndex) -> Panel:
    def move(a: np.ndarray) -> np.ndarray:
        return pd.DataFrame(a, index=panel.index).reindex(index).to_numpy()

    return replace(
        panel,
        index=index,
        open=move(panel.open),
        high=move(panel.high),
        low=move(panel.low),
        close=move(panel.close),
    )


def trade_records(
    result: EngineResult, index: pd.DatetimeIndex, *, include_open: bool = False
) -> list[dict[str, Any]]:
    rows = []
    for t in [*result.trades, *(result.open_trades if include_open else [])]:
        closed = t.exit_bar is not None
        rows.append(
            {
                "symbol": result.symbols[t.asset],
                "direction": "long" if t.direction > 0 else "short",
                "entry_time": index[t.entry_bar].isoformat(),
                "exit_time": index[t.exit_bar].isoformat() if t.exit_bar is not None else None,
                "quantity": t.max_qty,
                "entry_price": t.avg_entry,
                "exit_price": t.avg_exit if closed else None,
                "gross_pnl": t.gross_pnl if closed else None,
                "commission": t.commission,
                "slippage": t.slippage,
                "net_pnl": t.net_pnl if closed else None,
                "return": t.net_pnl / t.entry_value if closed else None,
                "bars_held": (t.exit_bar if t.exit_bar is not None else len(index) - 1)
                - t.entry_bar,
                "exit_reason": t.exit_reason if closed else "open",
                "mfe": t.mfe,
                "mae": t.mae,
            }
        )
    return rows


def measure(
    result: EngineResult,
    index: pd.DatetimeIndex,
    ppy: float,
    rf: float,
    benchmark: np.ndarray | None = None,
) -> dict[str, dict[str, Any]]:
    return compute_metrics(
        result.index,
        result.equity,
        ppy=ppy,
        rf=rf,
        trades=trade_records(result, index),
        exposure=result.gross_exposure,
        turnover=result.turnover,
        commission=float(result.commission.sum()),
        slippage=float(result.slippage.sum()),
        benchmark=benchmark,
    )


def run_backtest(
    catalog: Catalog,
    config: BacktestConfig,
    *,
    market: MarketData | None = None,
    targets: np.ndarray | None = None,
) -> BacktestResult:
    """`market` avoids reloading data in sweeps; `targets` lets walk-forward supply stitched signals."""
    market = market or load_market(catalog, config)
    traded = market.bars[: len(config.datasets)]
    panel = build_panel(traded, config.end)
    start = start_position(panel.index, config.start)
    warnings = list(market.warnings)
    if targets is None:
        targets = strategy_targets(traded, config.strategy, panel.index, config.end)
        needed = strategy_warmup(config.strategy)
        if start < needed - 1:
            warnings.append(
                f"The strategy needs {needed} bars of history and only {start} precede the start date, "
                f"so it stays flat for the first {needed - 1 - start} bars."
            )
    if config.execution is Execution.SAME_CLOSE:
        warnings.append(
            "Orders fill at the close that generated the signal. This assumes information that is not available in practice."
        )
    if config.costs.is_free:
        warnings.append(
            "Commissions and slippage are zero, so the results are gross of trading costs."
        )
    engine = simulate(panel, targets, config, start)
    bench, label = run_benchmark(market, config, panel.index, start)
    if engine.ambiguous_bars:
        warnings.append(
            f"Bars that touched both the stop and the target: {engine.ambiguous_bars}. "
            f"The {config.risk.intrabar_policy} policy decided which came first."
        )
    if engine.ruined:
        warnings.append("The account lost all its capital.")
    if engine.halted_bar is not None:
        warnings.append(
            f"Trading stopped on {panel.index[engine.halted_bar].date()} after reaching the maximum drawdown."
        )
    if engine.open_trades:
        warnings.append(
            f"Positions still open at the end: {len(engine.open_trades)}. They count in the equity but not in the trade statistics."
        )
    rf = config.risk_free_rate
    metrics = measure(engine, panel.index, panel.ppy, rf, bench.equity)
    bench_metrics = measure(bench, panel.index, panel.ppy, rf)
    frame = pd.DataFrame(targets[start:], index=engine.index, columns=panel.symbols)
    return BacktestResult(
        config, engine, bench, label, panel.ppy, metrics, bench_metrics, frame, market, warnings
    )


# -- serialisation -----------------------------------------------------------------------------------


def _clean(values: np.ndarray, digits: int = 8) -> list[float | None]:
    return [None if v != v else round(float(v), digits) for v in values]


def histogram(values: np.ndarray, bins: int = 60) -> dict[str, list[float]]:
    v = values[np.isfinite(values)]
    if len(v) == 0:
        return {"edges": [], "counts": []}
    lo, hi = np.quantile(v, [0.001, 0.999]) if len(v) > 1000 else (v.min(), v.max())
    if hi <= lo:
        lo, hi = lo - 0.5, hi + 0.5
    counts, edges = np.histogram(np.clip(v, lo, hi), bins=min(bins, max(5, len(v))), range=(lo, hi))
    return {"edges": edges.tolist(), "counts": counts.astype(float).tolist()}


def result_payload(res: BacktestResult) -> dict[str, Any]:
    """JSON-ready view of a result, shared by the API, the reports and the experiment store."""
    e = res.engine
    index = build_index(res)
    window = min(max(int(res.ppy / 2), 20), max(len(e.equity) // 4, 20))
    times = [t.isoformat() for t in e.index]
    payload: dict[str, Any] = {
        "symbols": e.symbols,
        "strategy": res.config.strategy.label,
        "benchmark_label": res.benchmark_label,
        "periods_per_year": res.ppy,
        "start": times[0],
        "end": times[-1],
        "bars": len(times),
        "warnings": res.warnings,
        "metrics": res.metrics,
        "benchmark_metrics": res.benchmark_metrics,
        "series": {
            "time": times,
            "equity": _clean(e.equity, 4),
            "benchmark": _clean(res.benchmark.equity, 4),
            "gross_equity": _clean(e.equity + np.cumsum(e.commission + e.slippage), 4),
            "drawdown": _clean(drawdown_series(e.equity)),
            "benchmark_drawdown": _clean(drawdown_series(res.benchmark.equity)),
            "exposure": _clean(e.net_exposure, 6),
            "rolling_sharpe": _clean(
                rolling_sharpe(res.returns, window, res.ppy, res.config.risk_free_rate), 4
            ),
            "benchmark_rolling_sharpe": _clean(
                rolling_sharpe(res.benchmark_returns, window, res.ppy, res.config.risk_free_rate), 4
            ),
        },
        "prices": price_series(res),
        "rolling_window": window,
        "returns_histogram": histogram(res.returns),
        "calendar": calendar_returns(e.index, e.equity),
        "benchmark_calendar": calendar_returns(e.index, res.benchmark.equity),
        "drawdowns": drawdown_table(e.index, e.equity),
        "trades": trade_records(e, index, include_open=True),
        "orders": [
            {
                "id": o.id,
                "symbol": e.symbols[o.asset],
                "signal_time": index[o.signal_bar].isoformat(),
                "fill_time": index[o.fill_bar].isoformat() if o.fill_bar is not None else None,
                "target_quantity": o.target_qty,
                "reason": o.reason,
                "status": o.status,
                "note": o.note,
            }
            for o in e.orders
        ],
        "fills": [
            {
                "order_id": f.order_id,
                "symbol": e.symbols[f.asset],
                "time": index[f.bar].isoformat(),
                "side": "buy" if f.qty > 0 else "sell",
                "quantity": abs(f.qty),
                "reference_price": f.reference,
                "price": f.price,
                "commission": f.commission,
                "slippage": f.slippage,
                "reason": f.reason,
            }
            for f in e.fills
        ],
        "events": [{**ev, "time": index[ev["bar"]].isoformat()} for ev in e.events],
        "quality": [
            {"symbol": b.symbol, "status": q.status, "issues": [vars(i) for i in q.issues]}
            for b, q in zip(res.market.bars, res.market.quality, strict=True)
        ],
    }
    return payload


def price_series(res: BacktestResult, limit: int = 6) -> list[dict[str, Any]]:
    """Closing prices and strategy lines on the bars of the backtest, for the signal chart."""
    out = []
    for bars in res.market.bars[: min(len(res.config.datasets), limit)]:
        lines = strategy_overlays(res.config.strategy, bars)
        out.append(
            {
                "symbol": bars.symbol,
                "close": _clean(bars.close.reindex(res.engine.index).to_numpy(), 6),
                "overlays": [
                    {"name": k, "values": _clean(v.reindex(res.engine.index).to_numpy(), 6)}
                    for k, v in lines.items()
                ],
            }
        )
    return out


def build_index(res: BacktestResult) -> pd.DatetimeIndex:
    """Index the engine used, including warm-up bars, to translate bar numbers into dates."""
    return build_panel(res.market.bars[: len(res.config.datasets)], res.config.end).index
