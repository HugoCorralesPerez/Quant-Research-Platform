"""Data quality checks that gate every backtest.

Severity rules:

* ``critical`` — returns or fills computed from the data would be wrong. Blocks execution unless the
  user overrides it, and the override is recorded in the experiment.
* ``warning`` — results may be distorted; the user should look before trusting them.
* ``info`` — context worth knowing.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import numpy as np
import pandas as pd

from qrp.core.types import AssetClass, Bars, Frequency, PriceBasis
from qrp.data.importers import RawImport, Repairs

Severity = Literal["critical", "warning", "info"]
_SPLIT_RATIOS = (2.0, 3.0, 4.0, 5.0, 7.0, 8.0, 10.0, 15.0, 20.0, 25.0, 50.0, 1.5)
_HAS_CORPORATE_ACTIONS = {AssetClass.EQUITY, AssetClass.ETF}


@dataclass
class QualityIssue:
    code: str
    severity: Severity
    message: str
    count: int = 1
    samples: list[str] = field(default_factory=list)


@dataclass
class QualityReport:
    status: Literal["pass", "warn", "fail"]
    rows: int
    start: str | None
    end: str | None
    issues: list[QualityIssue]
    stats: dict[str, Any]
    checks_run: list[str]

    @property
    def blocking(self) -> list[QualityIssue]:
        return [i for i in self.issues if i.severity == "critical"]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _labels(index: pd.Index, limit: int = 5) -> list[str]:
    ts = pd.DatetimeIndex(index[:limit])
    return [t.strftime("%Y-%m-%d") if t == t.normalize() else t.isoformat() for t in ts]


def _robust_z(x: np.ndarray) -> np.ndarray:
    med = np.nanmedian(x)
    mad = 1.4826 * np.nanmedian(np.abs(x - med))
    if not np.isfinite(mad) or mad == 0:
        return np.zeros_like(x)
    return (x - med) / mad


def _longest_run(values: np.ndarray) -> tuple[int, int]:
    """Length and end position of the longest run of identical consecutive values."""
    best = run = 1
    end = 0
    for i in range(1, len(values)):
        run = run + 1 if values[i] == values[i - 1] else 1
        if run > best:
            best, end = run, i
    return best, end


def _check_calendar(bars: Bars, issues: list[QualityIssue], stats: dict[str, Any]) -> None:
    idx = bars.index
    if len(idx) < 3:
        return
    every_day = bars.asset_class is AssetClass.CRYPTO
    if bars.frequency is Frequency.DAY_1:
        days = idx.normalize()
        expected = pd.date_range(days[0], days[-1], freq="D" if every_day else "B")
        missing = expected.difference(days)
        ratio = len(missing) / max(len(expected), 1)
        stats["expected_sessions"] = len(expected)
        stats["missing_sessions"] = len(missing)
        stats["missing_ratio"] = ratio
        # Exchanges close about 9 to 11 weekdays a year, close to 4 %.
        tolerance = 0.0 if every_day else 0.045
        if len(missing):
            severity: Severity = "warning" if ratio > tolerance else "info"
            text = (
                f"Missing calendar days: {len(missing):,}"
                if every_day
                else f"Weekdays without a bar: {len(missing):,} ({ratio:.1%}); exchange holidays explain up to about 4 %"
            )
            issues.append(
                QualityIssue("missing_sessions", severity, text, len(missing), _labels(missing))
            )
            position = pd.Series(expected.isin(days)).to_numpy()
            run = longest = end = 0
            for i, present in enumerate(position):
                run = 0 if present else run + 1
                if run > longest:
                    longest, end = run, i
            stats["longest_gap_sessions"] = longest
            if longest > 5:
                issues.append(
                    QualityIssue(
                        "long_gap",
                        "warning",
                        f"the longest gap spans {longest} consecutive sessions",
                        longest,
                        _labels(expected[end - longest + 1 : end + 1]),
                    )
                )
        if not every_day:
            weekend = idx[idx.day_of_week >= 5]
            if len(weekend):
                issues.append(
                    QualityIssue(
                        "weekend_bars",
                        "warning",
                        f"Bars on a weekend, for an asset that trades on weekdays: {len(weekend):,}",
                        len(weekend),
                        _labels(weekend),
                    )
                )
    elif bars.frequency.is_intraday:
        step = pd.Timedelta(minutes=bars.frequency.minutes)
        delta = pd.Series(idx[1:] - idx[:-1])
        same_day = np.asarray(idx[1:].normalize() == idx[:-1].normalize())
        gap = delta.to_numpy() > step.to_timedelta64()
        if not every_day:
            gap &= same_day
        if gap.any():
            issues.append(
                QualityIssue(
                    "intraday_gaps",
                    "warning",
                    f"Gaps longer than one {bars.frequency.value} bar: {int(gap.sum()):,}",
                    int(gap.sum()),
                    _labels(idx[1:][gap]),
                )
            )
        misaligned = delta.to_numpy() < step.to_timedelta64()
        if misaligned.any():
            issues.append(
                QualityIssue(
                    "frequency_mismatch",
                    "critical",
                    f"Bars closer together than the declared {bars.frequency.value}: {int(misaligned.sum()):,}",
                    int(misaligned.sum()),
                    _labels(idx[1:][misaligned]),
                )
            )


def _check_prices(bars: Bars, issues: list[QualityIssue], stats: dict[str, Any]) -> None:
    f = bars.frame
    ohlc = f[["open", "high", "low", "close"]]
    nulls = ohlc.isna().any(axis=1)
    if nulls.any():
        issues.append(
            QualityIssue(
                "null_prices",
                "critical",
                f"Bars with a missing price: {int(nulls.sum()):,}",
                int(nulls.sum()),
                _labels(f.index[nulls]),
            )
        )
    infinite = np.isinf(ohlc.to_numpy()).any(axis=1)
    if infinite.any():
        issues.append(
            QualityIssue(
                "infinite_prices",
                "critical",
                "some prices are infinite",
                int(infinite.sum()),
                _labels(f.index[infinite]),
            )
        )
    non_positive = (ohlc <= 0).any(axis=1)
    if non_positive.any():
        issues.append(
            QualityIssue(
                "non_positive_prices",
                "critical",
                f"Bars with a price at or below zero, where percentage returns are undefined: {int(non_positive.sum()):,}",
                int(non_positive.sum()),
                _labels(f.index[non_positive]),
            )
        )
    if not bars.close_only:
        tol = 1e-4 * f["close"].abs()
        body_high = f[["open", "close", "low"]].max(axis=1)
        body_low = f[["open", "close", "high"]].min(axis=1)
        bad = (f["high"] < body_high - tol) | (f["low"] > body_low + tol)
        if bad.any():
            share = float(bad.mean())
            issues.append(
                QualityIssue(
                    "ohlc_inconsistent",
                    "critical" if share > 0.005 else "warning",
                    f"Bars with a high or low inside the open-close range: {int(bad.sum()):,}",
                    int(bad.sum()),
                    _labels(f.index[bad]),
                )
            )
    close = f["close"].where(f["close"] > 0)
    returns = np.log(close).diff()
    values = returns.to_numpy()
    if np.isfinite(values).sum() > 30:
        z = np.abs(_robust_z(values))
        jump = np.nan_to_num(z) > 15
        stats["max_abs_log_return"] = float(np.nanmax(np.abs(values)))
        if jump.any():
            issues.append(
                QualityIssue(
                    "extreme_returns",
                    "warning",
                    f"Returns more than 15 robust standard deviations from the median: {int(jump.sum()):,}",
                    int(jump.sum()),
                    _labels(f.index[jump]),
                )
            )
    if bars.asset_class in _HAS_CORPORATE_ACTIONS and bars.price_basis in {
        PriceBasis.RAW,
        PriceBasis.UNKNOWN,
        PriceBasis.SPLIT_ADJUSTED,
    }:
        ratio = (f["open"] / f["close"].shift(1)).to_numpy()
        ratio = np.where(ratio < 1, 1 / np.where(ratio == 0, np.nan, ratio), ratio)
        split = np.zeros(len(ratio), dtype=bool)
        for r in _SPLIT_RATIOS:
            split |= np.abs(np.nan_to_num(ratio) / r - 1) < 0.02
        if split.any():
            issues.append(
                QualityIssue(
                    "possible_unadjusted_split",
                    "critical",
                    f"{int(split.sum())} overnight moves match a stock split ratio; the prices look unadjusted",
                    int(split.sum()),
                    _labels(f.index[split]),
                )
            )
    finite = f["close"].dropna().to_numpy()
    if len(finite) > 10:
        run, end = _longest_run(finite)
        stats["longest_stale_run"] = run
        if run >= 5:
            issues.append(
                QualityIssue(
                    "stale_prices",
                    "warning",
                    f"the close repeats for {run} consecutive bars",
                    run,
                    _labels(f["close"].dropna().index[end - run + 1 : end + 1]),
                )
            )


def _check_volume(bars: Bars, issues: list[QualityIssue]) -> None:
    v = bars.frame["volume"]
    if not bars.has_volume or v.isna().all():
        issues.append(
            QualityIssue(
                "no_volume", "info", "there is no volume; volume indicators are unavailable", 0
            )
        )
        return
    negative = v < 0
    if negative.any():
        issues.append(
            QualityIssue(
                "negative_volume",
                "critical",
                f"Bars with negative volume: {int(negative.sum()):,}",
                int(negative.sum()),
                _labels(v.index[negative]),
            )
        )
    zero = v == 0
    if zero.mean() > 0.01:
        issues.append(
            QualityIssue(
                "zero_volume",
                "warning",
                f"Bars with zero volume: {int(zero.sum()):,} ({zero.mean():.1%})",
                int(zero.sum()),
                _labels(v.index[zero]),
            )
        )
    if v.isna().any():
        issues.append(
            QualityIssue(
                "null_volume",
                "warning",
                f"Bars without volume: {int(v.isna().sum()):,}",
                int(v.isna().sum()),
                _labels(v.index[v.isna()]),
            )
        )
    positive = v.where(v > 0)
    # Compare with the recent median so that growth over the years is not reported as anomalous.
    relative = np.log(positive / positive.rolling(60, min_periods=20).median())
    spike = np.nan_to_num(_robust_z(relative.to_numpy())) > 8
    if spike.any():
        issues.append(
            QualityIssue(
                "volume_spikes",
                "info",
                f"Bars with unusually high volume: {int(spike.sum()):,}",
                int(spike.sum()),
                _labels(v.index[spike]),
            )
        )


def _check_basis(bars: Bars, issues: list[QualityIssue]) -> None:
    if bars.asset_class in _HAS_CORPORATE_ACTIONS:
        if bars.price_basis is PriceBasis.UNKNOWN:
            issues.append(
                QualityIssue(
                    "unknown_price_basis",
                    "warning",
                    "it is not declared whether prices are adjusted for splits and dividends",
                )
            )
        elif bars.price_basis is PriceBasis.SPLIT_ADJUSTED or bars.price_basis is PriceBasis.RAW:
            issues.append(
                QualityIssue(
                    "dividends_excluded",
                    "info",
                    "prices exclude dividends, so long returns are understated",
                )
            )
    if "adj_close" in bars.frame:
        f = bars.frame
        factor = f["adj_close"] / f["close"]
        differs = bool((factor.dropna().sub(1).abs() > 1e-6).any())
        if differs and bars.price_basis is PriceBasis.TOTAL_RETURN:
            issues.append(
                QualityIssue(
                    "basis_mismatch",
                    "critical",
                    "prices are declared total-return adjusted, but adj_close differs from close",
                )
            )
        elif differs:
            issues.append(
                QualityIssue(
                    "adjustment_available",
                    "info",
                    "adj_close is available; choose total-return prices to include dividends and splits",
                )
            )


def assess(bars: Bars, now: pd.Timestamp | None = None) -> QualityReport:
    """Run every check on canonical bars."""
    issues: list[QualityIssue] = []
    f = bars.frame
    stats: dict[str, Any] = {}
    if f.empty:
        issue = QualityIssue("empty", "critical", "there are no bars in the selected period")
        return QualityReport("fail", 0, None, None, [issue], stats, ["empty"])
    if not f.index.is_unique or not f.index.is_monotonic_increasing:
        issues.append(
            QualityIssue("index_order", "critical", "timestamps are not unique and increasing")
        )
    now = now or pd.Timestamp.now(tz="UTC")
    future = f.index[f.index > now + pd.Timedelta(days=1)]
    if len(future):
        issues.append(
            QualityIssue(
                "future_timestamps",
                "critical",
                f"Bars dated in the future: {len(future):,}",
                len(future),
                _labels(future),
            )
        )
    if len(f) < 60:
        issues.append(
            QualityIssue(
                "short_history",
                "warning",
                f"Too few bars for reliable statistics: {len(f):,}",
                len(f),
            )
        )
    _check_prices(bars, issues, stats)
    _check_volume(bars, issues)
    _check_basis(bars, issues)
    if f.index.is_monotonic_increasing and f.index.is_unique:
        _check_calendar(bars, issues, stats)
    return _finish(bars, issues, stats)


def _finish(bars: Bars, issues: list[QualityIssue], stats: dict[str, Any]) -> QualityReport:
    order = {"critical": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: order[i.severity])
    levels = {i.severity for i in issues}
    status: Literal["pass", "warn", "fail"] = (
        "fail" if "critical" in levels else "warn" if "warning" in levels else "pass"
    )
    return QualityReport(
        status=status,
        rows=len(bars),
        start=bars.index[0].isoformat(),
        end=bars.index[-1].isoformat(),
        issues=issues,
        stats=stats,
        checks_run=["prices", "volume", "price_basis", "calendar", "timestamps", "history"],
    )


def assess_import(raw: RawImport, repairs: Repairs, bars: Bars) -> QualityReport:
    """Quality of an imported file: problems found while parsing plus the checks on the bars."""
    report = assess(bars)
    extra: list[QualityIssue] = []
    if repairs.dropped_bad_timestamps:
        share = repairs.dropped_bad_timestamps / len(raw.frame)
        extra.append(
            QualityIssue(
                "unparseable_dates",
                "critical" if share > 0.01 else "warning",
                f"Rows dropped because their date cannot be read: {repairs.dropped_bad_timestamps:,}",
                repairs.dropped_bad_timestamps,
            )
        )
    for col, count in raw.bad_numbers.items():
        extra.append(
            QualityIssue(
                "format_errors", "critical", f"{count} values in {col} are not numbers", count
            )
        )
    if repairs.dropped_empty_rows:
        extra.append(
            QualityIssue(
                "empty_rows",
                "warning",
                f"Rows dropped because they had no price: {repairs.dropped_empty_rows:,}",
                repairs.dropped_empty_rows,
            )
        )
    if repairs.exact_duplicates:
        extra.append(
            QualityIssue(
                "exact_duplicates",
                "warning",
                f"{repairs.exact_duplicates} repeated rows were removed",
                repairs.exact_duplicates,
            )
        )
    if repairs.conflicting_duplicates:
        extra.append(
            QualityIssue(
                "conflicting_duplicates",
                "critical",
                f"Repeated timestamps with different prices, of which the last was kept: {repairs.conflicting_duplicates:,}",
                repairs.conflicting_duplicates,
            )
        )
    if repairs.reordered:
        extra.append(
            QualityIssue(
                "unordered_dates", "warning", "rows were not in date order and were sorted"
            )
        )
    if len(raw.currencies) > 1:
        extra.append(
            QualityIssue(
                "mixed_currencies",
                "critical",
                f"the file mixes currencies: {', '.join(raw.currencies)}",
                len(raw.currencies),
            )
        )
    elif raw.currencies and raw.currencies[0] != bars.currency:
        extra.append(
            QualityIssue(
                "currency_mismatch",
                "critical",
                f"the file says {raw.currencies[0]} but the dataset is declared in {bars.currency}",
            )
        )
    report = _finish(bars, [*extra, *report.issues], report.stats)
    report.checks_run = ["format", "duplicates", "ordering", "currency", *report.checks_run]
    return report
