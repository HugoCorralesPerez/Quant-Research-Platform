"""Performance and risk metrics.

Every metric is returned with a status, because a number without its reliability is misleading:

* ``ok`` — enough data for the usual interpretation.
* ``low_confidence`` — computed, but the sample is too small to rely on it.
* ``undefined`` — cannot be computed; the value is None and the note says why.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy import stats

Status = Literal["ok", "low_confidence", "undefined"]

MIN_RETURNS = 60  # below this, ratios of a daily series are mostly noise
MIN_TRADES = 30
_EULER = 0.5772156649015329


@dataclass
class Metric:
    value: float | None
    status: Status = "ok"
    note: str = ""


@dataclass(frozen=True)
class Definition:
    id: str
    label: str
    group: str  # return | risk | ratio | trades | relative | costs
    unit: str  # percent | ratio | currency | bars | count | probability
    formula: str
    better: Literal["higher", "lower", "none"] = "none"
    note: str = ""


DEFINITIONS: dict[str, Definition] = {
    d.id: d
    for d in [
        Definition(
            "total_return",
            "Total return",
            "return",
            "percent",
            "E_T / E_0 − 1",
            "higher",
            "Net of costs.",
        ),
        Definition(
            "gross_return",
            "Gross return",
            "return",
            "percent",
            "(E_T + Σ commissions + Σ slippage) / E_0 − 1",
            "higher",
            "Adds back the costs paid by the same trades. It is not a re-run without costs, where position sizes would differ.",
        ),
        Definition(
            "cagr",
            "CAGR",
            "return",
            "percent",
            "(E_T / E_0)^(1/Y) − 1,  Y = calendar days / 365.25",
            "higher",
        ),
        Definition(
            "annualized_return",
            "Annualized return",
            "return",
            "percent",
            "mean(r) · ppy",
            "higher",
            "Arithmetic. It exceeds the CAGR by about half the variance.",
        ),
        Definition(
            "volatility", "Volatility", "risk", "percent", "stdev(r) · √ppy,  sample stdev", "lower"
        ),
        Definition(
            "downside_deviation",
            "Downside deviation",
            "risk",
            "percent",
            "√(mean(min(r − r_f, 0)²)) · √ppy",
            "lower",
            "The mean runs over all periods, not only the negative ones.",
        ),
        Definition(
            "max_drawdown",
            "Maximum drawdown",
            "risk",
            "percent",
            "min_t (E_t / max_{s≤t} E_s − 1)",
            "higher",
        ),
        Definition(
            "max_drawdown_duration",
            "Longest drawdown",
            "risk",
            "bars",
            "longest run of bars below a previous peak",
            "lower",
        ),
        Definition(
            "var_95",
            "VaR 95 %",
            "risk",
            "percent",
            "−quantile_{5 %}(r)",
            "lower",
            "One period, historical. A positive number is a loss.",
        ),
        Definition(
            "cvar_95",
            "CVaR 95 %",
            "risk",
            "percent",
            "−mean(r | r ≤ −VaR_95)",
            "lower",
            "Average loss in the worst 5 % of periods.",
        ),
        Definition("var_99", "VaR 99 %", "risk", "percent", "−quantile_{1 %}(r)", "lower"),
        Definition("cvar_99", "CVaR 99 %", "risk", "percent", "−mean(r | r ≤ −VaR_99)", "lower"),
        Definition(
            "skewness",
            "Skewness",
            "risk",
            "ratio",
            "bias-corrected third standardised moment of r",
            "higher",
        ),
        Definition(
            "kurtosis",
            "Excess kurtosis",
            "risk",
            "ratio",
            "bias-corrected fourth standardised moment of r − 3",
            "lower",
        ),
        Definition(
            "sharpe",
            "Sharpe ratio",
            "ratio",
            "ratio",
            "√ppy · mean(r − r_f) / stdev(r − r_f)",
            "higher",
        ),
        Definition(
            "sharpe_se",
            "Sharpe standard error",
            "ratio",
            "ratio",
            "√ppy · √((1 − γ₃·SR + (γ₄−1)/4·SR²)/(T−1)),  SR per period",
            "lower",
            "Accounts for skewness and fat tails, not for autocorrelation.",
        ),
        Definition(
            "psr",
            "Probabilistic Sharpe",
            "ratio",
            "probability",
            "Φ(SR / se(SR))",
            "higher",
            "Probability that the true Sharpe ratio is above zero (Bailey and López de Prado, 2012). Ignores how many variants were tried.",
        ),
        Definition(
            "sortino",
            "Sortino ratio",
            "ratio",
            "ratio",
            "mean(r − r_f) · ppy / downside deviation",
            "higher",
        ),
        Definition(
            "calmar", "Calmar ratio", "ratio", "ratio", "CAGR / |maximum drawdown|", "higher"
        ),
        Definition(
            "recovery_factor",
            "Recovery factor",
            "ratio",
            "ratio",
            "(E_T − E_0) / max_t (peak_t − E_t)",
            "higher",
            "Both in currency.",
        ),
        Definition(
            "total_trades", "Closed trades", "trades", "count", "round trips from flat to flat"
        ),
        Definition(
            "win_rate",
            "Win rate",
            "trades",
            "percent",
            "trades with net profit > 0 / closed trades",
            "higher",
        ),
        Definition(
            "avg_win",
            "Average win",
            "trades",
            "currency",
            "mean net profit of winning trades",
            "higher",
        ),
        Definition(
            "avg_loss",
            "Average loss",
            "trades",
            "currency",
            "mean net profit of losing trades",
            "higher",
        ),
        Definition(
            "profit_factor",
            "Profit factor",
            "trades",
            "ratio",
            "Σ net wins / |Σ net losses|",
            "higher",
        ),
        Definition(
            "expectancy",
            "Expectancy",
            "trades",
            "currency",
            "mean net profit per closed trade",
            "higher",
        ),
        Definition(
            "avg_holding", "Average holding period", "trades", "bars", "mean(exit bar − entry bar)"
        ),
        Definition(
            "max_consecutive_losses",
            "Maximum consecutive losses",
            "trades",
            "count",
            "longest run of losing trades",
            "lower",
        ),
        Definition(
            "exposure", "Time in market", "costs", "percent", "share of bars with an open position"
        ),
        Definition(
            "turnover",
            "Annual turnover",
            "costs",
            "ratio",
            "Σ traded value / equity / years",
            "lower",
        ),
        Definition(
            "total_commission", "Commissions", "costs", "currency", "Σ commissions", "lower"
        ),
        Definition(
            "total_slippage",
            "Slippage",
            "costs",
            "currency",
            "Σ |fill − reference| · units",
            "lower",
        ),
        Definition(
            "cost_drag", "Cost drag", "costs", "percent", "gross return − total return", "lower"
        ),
        Definition(
            "alpha",
            "Alpha",
            "relative",
            "percent",
            "ppy · intercept of (r − r_f) on (r_b − r_f)",
            "higher",
        ),
        Definition("beta", "Beta", "relative", "ratio", "cov(r, r_b) / var(r_b)"),
        Definition(
            "correlation", "Correlation with benchmark", "relative", "ratio", "corr(r, r_b)"
        ),
        Definition(
            "tracking_error", "Tracking error", "relative", "percent", "stdev(r − r_b) · √ppy"
        ),
        Definition(
            "information_ratio",
            "Information ratio",
            "relative",
            "ratio",
            "ppy · mean(r − r_b) / tracking error",
            "higher",
        ),
        Definition(
            "excess_return", "Excess CAGR", "relative", "percent", "CAGR − benchmark CAGR", "higher"
        ),
    ]
}


# -- building blocks ---------------------------------------------------------------------------------


def simple_returns(equity: np.ndarray) -> np.ndarray:
    e = np.asarray(equity, dtype=float)
    prev = e[:-1]
    return np.divide(e[1:], prev, out=np.ones(len(prev)), where=prev > 0) - 1.0


def period_rate(annual: float, ppy: float) -> float:
    return (1.0 + annual) ** (1.0 / ppy) - 1.0


def drawdown_series(equity: np.ndarray) -> np.ndarray:
    e = np.asarray(equity, dtype=float)
    return e / np.maximum.accumulate(e) - 1.0


def historical_var(returns: np.ndarray, level: float = 0.95) -> float:
    """Loss exceeded with probability 1 − level. Linear interpolation between order statistics."""
    return float(-np.quantile(np.asarray(returns, dtype=float), 1.0 - level))


def historical_cvar(returns: np.ndarray, level: float = 0.95) -> float:
    """Mean loss at or beyond the historical VaR."""
    r = np.asarray(returns, dtype=float)
    cut = np.quantile(r, 1.0 - level)
    return float(-r[r <= cut].mean())


def sharpe_ratio(returns: np.ndarray, ppy: float, rf: float = 0.0) -> float | None:
    r = np.asarray(returns, dtype=float) - period_rate(rf, ppy)
    if len(r) < 2:
        return None
    sd = r.std(ddof=1)
    if sd < 1e-14:
        return None
    return float(r.mean() / sd * math.sqrt(ppy))


def sharpe_standard_error(returns: np.ndarray, ppy: float, rf: float = 0.0) -> float | None:
    """Annualised standard error of the Sharpe ratio for non-normal returns (Mertens, 2002)."""
    annual = sharpe_ratio(returns, ppy, rf)
    if annual is None or len(returns) < 4:
        return None
    sr = annual / math.sqrt(ppy)
    skew = float(stats.skew(returns))
    kurt = float(stats.kurtosis(returns, fisher=False))
    variance = (1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr**2) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(ppy) if variance > 0 else None


def probabilistic_sharpe(
    returns: np.ndarray, ppy: float, rf: float = 0.0, threshold: float = 0.0
) -> float | None:
    """Probability that the true annual Sharpe ratio exceeds `threshold`."""
    sr, se = sharpe_ratio(returns, ppy, rf), sharpe_standard_error(returns, ppy, rf)
    if sr is None or not se:
        return None
    return float(stats.norm.cdf((sr - threshold) / se))


def expected_max_sharpe(trial_sharpes: Sequence[float]) -> float:
    """Expected best Sharpe ratio among N skill-less trials (Bailey and López de Prado, 2014)."""
    s = np.asarray(trial_sharpes, dtype=float)
    n = len(s)
    if n < 2:
        return 0.0
    z = (1 - _EULER) * stats.norm.ppf(1 - 1 / n) + _EULER * stats.norm.ppf(1 - 1 / (n * math.e))
    return float(s.std(ddof=1) * z)


def deflated_sharpe(
    returns: np.ndarray, trial_sharpes: Sequence[float], ppy: float, rf: float = 0.0
) -> float | None:
    """PSR measured against the best Sharpe ratio expected by luck from that many trials."""
    return probabilistic_sharpe(returns, ppy, rf, expected_max_sharpe(trial_sharpes))


def longest_run(mask: np.ndarray) -> int:
    best = run = 0
    for flag in mask:
        run = run + 1 if flag else 0
        best = max(best, run)
    return best


# -- summary -----------------------------------------------------------------------------------------


def compute_metrics(
    index: pd.DatetimeIndex,
    equity: np.ndarray,
    *,
    ppy: float,
    rf: float = 0.0,
    trades: list[dict[str, Any]] | None = None,
    exposure: np.ndarray | None = None,
    turnover: np.ndarray | None = None,
    commission: float = 0.0,
    slippage: float = 0.0,
    benchmark: np.ndarray | None = None,
) -> dict[str, dict[str, Any]]:
    """All metrics for an equity curve. `trades` holds closed trades with net_pnl and bars_held."""
    e = np.asarray(equity, dtype=float)
    r = simple_returns(e)
    n = len(r)
    out: dict[str, Metric] = {}

    def undefined(ids: list[str], note: str) -> None:
        for i in ids:
            out[i] = Metric(None, "undefined", note)

    small: Status = "ok" if n >= MIN_RETURNS else "low_confidence"
    small_note = "" if n >= MIN_RETURNS else f"only {n} returns"

    total = float(e[-1] / e[0] - 1.0)
    out["total_return"] = Metric(total)
    out["gross_return"] = Metric(float((e[-1] + commission + slippage) / e[0] - 1.0))
    out["cost_drag"] = Metric(float((commission + slippage) / e[0]))
    out["total_commission"] = Metric(float(commission))
    out["total_slippage"] = Metric(float(slippage))
    years = (index[-1] - index[0]).total_seconds() / (365.25 * 86400)

    cagr: float | None = None
    if years <= 0 or n < 2:
        undefined(
            [
                "cagr",
                "annualized_return",
                "volatility",
                "downside_deviation",
                "calmar",
                "sharpe",
                "sharpe_se",
                "psr",
                "sortino",
                "var_95",
                "cvar_95",
                "var_99",
                "cvar_99",
                "skewness",
                "kurtosis",
            ],
            "fewer than two returns",
        )
    else:
        ratio = max(e[-1] / e[0], 0.0)
        with np.errstate(over="ignore"):
            cagr = float(np.float64(ratio) ** (1.0 / years) - 1.0)
        if years < 1:
            out["cagr"] = Metric(
                cagr if math.isfinite(cagr) else None,
                "low_confidence",
                "annualises less than one year",
            )
        else:
            out["cagr"] = Metric(cagr)
        out["annualized_return"] = Metric(float(r.mean() * ppy), small, small_note)
        vol = float(r.std(ddof=1) * math.sqrt(ppy))
        out["volatility"] = Metric(vol, small, small_note)
        rf_p = period_rate(rf, ppy)
        dd = float(math.sqrt(np.mean(np.minimum(r - rf_p, 0.0) ** 2)) * math.sqrt(ppy))
        out["downside_deviation"] = Metric(dd, small, small_note)
        sr = sharpe_ratio(r, ppy, rf)
        if sr is None:
            undefined(["sharpe", "sharpe_se", "psr"], "returns do not vary")
        else:
            out["sharpe"] = Metric(sr, small, small_note)
            se, psr = sharpe_standard_error(r, ppy, rf), probabilistic_sharpe(r, ppy, rf)
            out["sharpe_se"] = (
                Metric(se, small, small_note)
                if se
                else Metric(None, "undefined", "too few returns")
            )
            out["psr"] = (
                Metric(psr, small, small_note)
                if psr is not None
                else Metric(None, "undefined", "too few returns")
            )
        out["sortino"] = (
            Metric(float((r.mean() - rf_p) * ppy / dd), small, small_note)
            if dd > 1e-14
            else Metric(None, "undefined", "there are no returns below the risk-free rate")
        )
        for level in (95, 99):
            tail = n * (100 - level) / 100
            status: Status = "ok" if tail >= 5 else "low_confidence"
            note = "" if tail >= 5 else f"the tail holds about {tail:.1f} observations"
            out[f"var_{level}"] = Metric(historical_var(r, level / 100), status, note)
            out[f"cvar_{level}"] = Metric(historical_cvar(r, level / 100), status, note)
        if n >= 4 and vol > 1e-14:
            out["skewness"] = Metric(float(stats.skew(r, bias=False)), small, small_note)
            out["kurtosis"] = Metric(float(stats.kurtosis(r, bias=False)), small, small_note)
        else:
            undefined(["skewness", "kurtosis"], "too few returns")

    curve = drawdown_series(e)
    mdd = float(curve.min())
    out["max_drawdown"] = Metric(mdd)
    out["max_drawdown_duration"] = Metric(float(longest_run(curve < -1e-12)))
    if mdd < -1e-12:
        if cagr is not None:
            out["calmar"] = Metric(cagr / abs(mdd), out["cagr"].status, out["cagr"].note)
        out["recovery_factor"] = Metric(
            float((e[-1] - e[0]) / np.max(np.maximum.accumulate(e) - e))
        )
    else:
        undefined(["calmar", "recovery_factor"], "there was no drawdown")

    _trade_metrics(out, trades or [], undefined)

    if exposure is not None:
        out["exposure"] = Metric(float(np.mean(np.abs(exposure) > 1e-9)))
    if turnover is not None and years > 0:
        out["turnover"] = Metric(float(np.sum(turnover) / years))
    if benchmark is not None:
        _relative_metrics(
            out,
            r,
            simple_returns(benchmark),
            np.asarray(benchmark, dtype=float),
            years,
            ppy,
            rf,
            small,
            small_note,
        )
    return {k: asdict(v) for k, v in out.items()}


def _trade_metrics(out: dict[str, Metric], trades: list[dict[str, Any]], undefined: Any) -> None:
    count = len(trades)
    out["total_trades"] = Metric(float(count))
    ids = [
        "win_rate",
        "avg_win",
        "avg_loss",
        "profit_factor",
        "expectancy",
        "avg_holding",
        "max_consecutive_losses",
    ]
    if not count:
        undefined(ids, "there are no closed trades")
        return
    status: Status = "ok" if count >= MIN_TRADES else "low_confidence"
    note = "" if count >= MIN_TRADES else f"only {count} closed trades"
    pnl = np.array([t["net_pnl"] for t in trades])
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    out["win_rate"] = Metric(len(wins) / count, status, note)
    out["avg_win"] = (
        Metric(float(wins.mean()), status, note)
        if len(wins)
        else Metric(None, "undefined", "no winning trades")
    )
    out["avg_loss"] = (
        Metric(float(losses.mean()), status, note)
        if len(losses)
        else Metric(None, "undefined", "no losing trades")
    )
    out["profit_factor"] = (
        Metric(float(wins.sum() / -losses.sum()), status, note)
        if len(losses)
        else Metric(None, "undefined", "no losing trades, so the ratio is infinite")
    )
    out["expectancy"] = Metric(float(pnl.mean()), status, note)
    out["avg_holding"] = Metric(float(np.mean([t["bars_held"] for t in trades])), status, note)
    out["max_consecutive_losses"] = Metric(float(longest_run(pnl < 0)), status, note)


def _relative_metrics(
    out: dict[str, Metric],
    r: np.ndarray,
    b: np.ndarray,
    bench: np.ndarray,
    years: float,
    ppy: float,
    rf: float,
    status: Status,
    note: str,
) -> None:
    ids = ["alpha", "beta", "correlation", "tracking_error", "information_ratio"]
    var_b = b.var(ddof=1) if len(b) > 2 else 0.0
    if len(r) != len(b) or var_b < 1e-18:
        for i in ids:
            out[i] = Metric(None, "undefined", "the benchmark does not vary")
        return
    rf_p = period_rate(rf, ppy)
    beta = float(np.cov(r, b, ddof=1)[0, 1] / var_b)
    out["beta"] = Metric(beta, status, note)
    out["alpha"] = Metric(float(((r.mean() - rf_p) - beta * (b.mean() - rf_p)) * ppy), status, note)
    out["correlation"] = (
        Metric(float(np.corrcoef(r, b)[0, 1]), status, note)
        if r.std() > 1e-14
        else Metric(None, "undefined", "returns do not vary")
    )
    active = r - b
    te = float(active.std(ddof=1) * math.sqrt(ppy))
    out["tracking_error"] = Metric(te, status, note)
    out["information_ratio"] = (
        Metric(float(active.mean() * ppy / te), status, note)
        if te > 1e-12
        else Metric(None, "undefined", "the strategy equals its benchmark")
    )
    cagr = out["cagr"].value
    if cagr is not None and years > 0:
        bench_cagr = float((bench[-1] / bench[0]) ** (1 / years) - 1)
        out["excess_return"] = Metric(cagr - bench_cagr, out["cagr"].status, out["cagr"].note)


# -- calendar tables ---------------------------------------------------------------------------------


def calendar_returns(
    index: pd.DatetimeIndex, equity: np.ndarray
) -> dict[str, list[dict[str, Any]]]:
    """Returns per calendar month and year. The first period starts from the initial equity."""
    s = pd.Series(np.asarray(equity, dtype=float), index=index.tz_localize(None))

    def by(freq: str) -> list[tuple[pd.Period, float]]:
        periods = pd.DatetimeIndex(s.index).to_period(freq)
        last = s.groupby(periods).last()
        change = last / last.shift(1).fillna(s.iloc[0]) - 1.0
        return list(zip(pd.PeriodIndex(change.index), change.tolist(), strict=True))

    first, end = s.index[0], s.index[-1]
    return {
        "monthly": [{"year": p.year, "month": p.month, "value": v} for p, v in by("M")],
        "annual": [
            {
                "year": p.year,
                "value": v,
                "partial": bool(
                    (p.start_time + pd.Timedelta(days=6) < first)
                    or (p.end_time - pd.Timedelta(days=6) > end)
                ),
            }
            for p, v in by("Y")
        ],
    }


def drawdown_table(
    index: pd.DatetimeIndex, equity: np.ndarray, limit: int = 5
) -> list[dict[str, Any]]:
    """Deepest drawdowns with their peak, trough and recovery dates."""
    e = np.asarray(equity, dtype=float)
    peaks = np.maximum.accumulate(e)
    under = e < peaks * (1 - 1e-12)
    out: list[dict[str, Any]] = []
    i, n = 0, len(e)
    while i < n:
        if not under[i]:
            i += 1
            continue
        j = i
        while j < n and under[j]:
            j += 1
        trough = i + int(np.argmin(e[i:j]))
        out.append(
            {
                "peak": index[i - 1].isoformat(),
                "trough": index[trough].isoformat(),
                "recovery": index[j].isoformat() if j < n else None,
                "depth": float(e[trough] / peaks[trough] - 1),
                "bars": j - i + (1 if j < n else 0),
            }
        )
        i = j
    return sorted(out, key=lambda d: float(d["depth"]))[:limit]


def rolling_sharpe(returns: np.ndarray, window: int, ppy: float, rf: float = 0.0) -> np.ndarray:
    """Aligned on the equity curve: element 0 has no return, so the output is one longer."""
    from qrp.indicators.core import rolling_std, sma

    s = pd.Series(np.concatenate([[np.nan], np.asarray(returns) - period_rate(rf, ppy)]))
    sd = rolling_std(s, window)
    return (sma(s, window) / sd.where(sd > 1e-12) * math.sqrt(ppy)).to_numpy()


def value_of(metrics: dict[str, dict[str, Any]], key: str) -> float | None:
    item = metrics.get(key)
    return None if item is None else item["value"]
