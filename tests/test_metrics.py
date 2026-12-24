"""Performance metrics against values computed by hand or by an independent library."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from qrp.analytics import metrics as m


def idx(n: int, start: str = "2020-01-01", freq: str = "D") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq=freq, tz="UTC")


def val(out: dict, key: str) -> float:
    assert out[key]["value"] is not None, key
    return out[key]["value"]


EQUITY = np.array([100.0, 110, 99, 108.9, 98.01])  # returns +10 %, -10 %, +10 %, -10 %


class TestByHand:
    out = m.compute_metrics(idx(5), EQUITY, ppy=252)

    def test_returns(self) -> None:
        np.testing.assert_allclose(m.simple_returns(EQUITY), [0.1, -0.1, 0.1, -0.1])
        assert val(self.out, "total_return") == pytest.approx(-0.0199)
        assert val(self.out, "annualized_return") == pytest.approx(0, abs=1e-12)

    def test_cagr_uses_calendar_time(self) -> None:
        index = pd.DatetimeIndex(["2020-01-01", "2021-01-01", "2022-01-01"], tz="UTC")
        out = m.compute_metrics(index, np.array([100, 90, 121.0]), ppy=1)
        years = 731 / 365.25
        assert val(out, "cagr") == pytest.approx(1.21 ** (1 / years) - 1)

    def test_volatility(self) -> None:
        # Deviations are all 0.1, so the sample variance is 4 * 0.01 / 3.
        assert val(self.out, "volatility") == pytest.approx(math.sqrt(0.04 / 3) * math.sqrt(252))

    def test_drawdown(self) -> None:
        # Peak 110, trough 98.01.
        assert val(self.out, "max_drawdown") == pytest.approx(98.01 / 110 - 1)
        assert val(self.out, "max_drawdown_duration") == 3

    def test_downside_deviation_and_sortino(self) -> None:
        r = np.array([0.03, -0.01, 0.02, -0.02])
        eq = np.concatenate([[1], np.cumprod(1 + r)])
        out = m.compute_metrics(idx(5), eq, ppy=100)
        dd = math.sqrt((0.01**2 + 0.02**2) / 4) * 10
        assert val(out, "downside_deviation") == pytest.approx(dd)
        assert val(out, "sortino") == pytest.approx(0.005 * 100 / dd)

    def test_sharpe(self) -> None:
        r = np.array([0.03, -0.01, 0.02, -0.02])
        sd = math.sqrt(((0.025**2 + 0.015**2) * 2) / 3)
        assert m.sharpe_ratio(r, 100) == pytest.approx(0.005 / sd * 10)
        rf = 0.05
        per = 1.05 ** (1 / 100) - 1
        assert m.sharpe_ratio(r, 100, rf) == pytest.approx((0.005 - per) / sd * 10)

    def test_var_and_cvar(self) -> None:
        r = np.arange(-10, 11) / 100  # -10 % … +10 %, 21 values
        # The 5 % quantile of 21 ordered values is the second smallest.
        assert m.historical_var(r, 0.95) == pytest.approx(0.09)
        assert m.historical_cvar(r, 0.95) == pytest.approx(0.095)

    def test_recovery_and_calmar(self) -> None:
        eq = np.array([100, 120, 90, 150.0])
        out = m.compute_metrics(
            pd.date_range("2020-01-01", periods=4, freq="365D", tz="UTC"), eq, ppy=1
        )
        assert val(out, "recovery_factor") == pytest.approx(50 / 30)
        assert val(out, "calmar") == pytest.approx(val(out, "cagr") / 0.25)

    def test_trades(self) -> None:
        pnl = [100, -50, -30, 200, -20, -10, -40, 60]
        trades = [{"net_pnl": p, "bars_held": i} for i, p in enumerate(pnl)]
        out = m.compute_metrics(idx(5), EQUITY, ppy=252, trades=trades)
        assert val(out, "win_rate") == 3 / 8
        assert val(out, "avg_win") == 120
        assert val(out, "avg_loss") == -30
        assert val(out, "profit_factor") == pytest.approx(360 / 150)
        assert val(out, "expectancy") == pytest.approx(210 / 8)
        assert val(out, "max_consecutive_losses") == 3
        assert val(out, "avg_holding") == 3.5
        assert out["win_rate"]["status"] == "low_confidence"

    def test_gross_return_adds_costs_back(self) -> None:
        out = m.compute_metrics(idx(5), EQUITY, ppy=252, commission=1.5, slippage=0.5)
        assert val(out, "gross_return") - val(out, "total_return") == pytest.approx(0.02)
        assert val(out, "cost_drag") == pytest.approx(0.02)


class TestAgainstLibraries:
    rng = np.random.default_rng(0)
    b = rng.normal(0.0004, 0.01, 1500)
    r = 0.0002 + 0.7 * b + rng.standard_t(5, 1500) * 0.004

    def test_beta_and_alpha(self) -> None:
        eq = np.concatenate([[1], np.cumprod(1 + self.r)])
        bench = np.concatenate([[1], np.cumprod(1 + self.b)])
        out = m.compute_metrics(idx(1501), eq, ppy=252, benchmark=bench)
        fit = stats.linregress(self.b, self.r)
        assert val(out, "beta") == pytest.approx(fit.slope)
        assert val(out, "alpha") == pytest.approx(fit.intercept * 252)
        assert val(out, "correlation") == pytest.approx(fit.rvalue)

    def test_sharpe_standard_error_matches_simulation(self) -> None:
        rng = np.random.default_rng(1)
        n = 500
        draws = rng.standard_t(6, (4000, n)) * 0.01 + 0.001
        sharpes = draws.mean(1) / draws.std(1, ddof=1) * math.sqrt(252)
        estimate = np.mean([m.sharpe_standard_error(d, 252) for d in draws[:200]])
        assert estimate == pytest.approx(sharpes.std(), rel=0.06)

    def test_expected_maximum_of_noise(self) -> None:
        rng = np.random.default_rng(2)
        best = rng.normal(0, 0.5, (4000, 100)).max(axis=1).mean()
        assert m.expected_max_sharpe(rng.normal(0, 0.5, 100)) == pytest.approx(best, rel=0.15)

    def test_deflated_is_stricter_than_probabilistic(self) -> None:
        trials = list(np.random.default_rng(3).normal(0, 0.4, 50))
        assert m.deflated_sharpe(self.r, trials, 252) < m.probabilistic_sharpe(self.r, 252)


class TestReliability:
    def test_short_sample_is_flagged(self) -> None:
        out = m.compute_metrics(idx(10), 100 + np.arange(10.0) % 3, ppy=252)
        assert out["cagr"]["status"] == "low_confidence"
        assert out["sharpe"]["status"] == "low_confidence"
        assert out["var_99"]["status"] == "low_confidence"

    def test_flat_equity_is_undefined_not_infinite(self) -> None:
        out = m.compute_metrics(
            idx(100), np.full(100, 100.0), ppy=252, benchmark=np.full(100, 100.0)
        )
        for key in ("sharpe", "sortino", "calmar", "recovery_factor", "win_rate", "beta"):
            assert out[key]["value"] is None
            assert out[key]["note"]

    def test_no_losing_trades(self) -> None:
        out = m.compute_metrics(idx(5), EQUITY, ppy=252, trades=[{"net_pnl": 5, "bars_held": 1}])
        assert out["profit_factor"]["status"] == "undefined"

    def test_every_metric_is_documented(self) -> None:
        eq = np.concatenate([[1], np.cumprod(1 + TestAgainstLibraries.r)])
        out = m.compute_metrics(
            idx(1501),
            eq,
            ppy=252,
            benchmark=eq,
            trades=[{"net_pnl": 1, "bars_held": 1}],
            exposure=np.ones(1501),
            turnover=np.zeros(1501),
        )
        assert set(out) == set(m.DEFINITIONS)


def test_monthly_returns_compound_to_the_total() -> None:
    rng = np.random.default_rng(5)
    eq = 100 * np.cumprod(1 + rng.normal(0, 0.01, 800))
    table = m.calendar_returns(idx(800, "2020-03-10"), eq)
    for key in ("monthly", "annual"):
        assert np.prod([1 + x["value"] for x in table[key]]) == pytest.approx(eq[-1] / eq[0])
    assert [y["partial"] for y in table["annual"]] == [True, False, True]


def test_drawdown_table() -> None:
    eq = np.array([100, 90, 100, 120, 60, 80, 130, 125.0])
    rows = m.drawdown_table(idx(8), eq)
    assert [round(r["depth"], 4) for r in rows] == [-0.5, -0.1, -0.0385]
    assert rows[0]["peak"].startswith("2020-01-04")
    assert rows[0]["trough"].startswith("2020-01-05")
    assert rows[0]["recovery"].startswith("2020-01-07")
    assert rows[2]["recovery"] is None


def test_rolling_sharpe_alignment() -> None:
    r = np.random.default_rng(0).normal(0, 0.01, 100)
    out = m.rolling_sharpe(r, 20, 252)
    assert len(out) == 101
    assert np.isnan(out[:20]).all()
    assert out[20] == pytest.approx(m.sharpe_ratio(r[:20], 252))
