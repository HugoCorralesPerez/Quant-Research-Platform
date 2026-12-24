"""Optimisers against closed forms, risk measures against theory, simulations against moments."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import stats

from qrp.config import Settings
from qrp.core.errors import ConfigError
from qrp.core.types import Bars
from qrp.data.bundled import seed
from qrp.data.catalog import Catalog
from qrp.db.session import Database
from qrp.montecarlo.engine import (
    METHODS,
    MonteCarloConfig,
    Scenario,
    draw,
    fit_student_t,
    simulate_returns,
)
from qrp.portfolio import estimators as est
from qrp.portfolio import optimizers as opt
from qrp.portfolio.analysis import (
    PortfolioConfig,
    analyse,
    describe_weights,
    rebalance_mask,
    rolling_weights,
    simulate_portfolios,
)
from qrp.risk import measures, scenarios
from qrp.risk.limits import RiskLimits, evaluate
from qrp.risk.service import RiskConfig, analyse_risk
from tests.conftest import make_bars, random_bars

WIDE = -50.0, 50.0  # limits so loose that the closed-form solutions apply


def random_problem(n: int, seed_: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed_)
    a = rng.normal(size=(n, n + 3))
    cov = a @ a.T / (n + 3) * 0.04 + np.eye(n) * 0.005
    return rng.uniform(0.01, 0.15, n), cov


@pytest.fixture(scope="module")
def catalog(tmp_path_factory) -> Catalog:
    c = Catalog(Database(Settings(data_dir=tmp_path_factory.mktemp("data"))))
    seed(c)
    return c


class TestEstimators:
    def test_covariance_by_hand(self) -> None:
        r = np.array([[0.01, 0.02], [0.03, -0.02], [-0.01, 0.03]])
        # Means 0.01 and 0.01; deviations (0, .02, -.02) and (.01, -.03, .02).
        cov = est.covariance(r, 1.0)
        assert cov[0, 0] == pytest.approx(0.0008 / 2)
        assert cov[1, 1] == pytest.approx(0.0014 / 2)
        assert cov[0, 1] == pytest.approx(-0.0010 / 2)
        assert est.correlation(cov)[0, 1] == pytest.approx(-0.001 / np.sqrt(0.0008 * 0.0014))
        np.testing.assert_allclose(est.covariance(r, 252), cov * 252)

    def test_shrinkage_reduces_extremes_but_keeps_the_trace(self) -> None:
        r = np.random.default_rng(0).normal(0, 0.01, (40, 8))
        sample, shrunk = est.covariance(r, 1), est.covariance(r, 1, "ledoit_wolf")
        assert np.linalg.cond(shrunk) < np.linalg.cond(sample)
        assert np.trace(shrunk) == pytest.approx(np.trace(sample) * 39 / 40, rel=1e-6)

    def test_bayes_stein_lies_between_the_mean_and_the_target(self) -> None:
        r = np.random.default_rng(1).normal([0.001, 0.0, -0.001], 0.01, (500, 3))
        raw, shrunk = est.expected_returns(r, 252), est.expected_returns(r, 252, "bayes_stein")
        assert np.ptp(shrunk) < np.ptp(raw)
        assert np.argsort(shrunk).tolist() == np.argsort(raw).tolist()

    def test_common_dates(self) -> None:
        a, b = make_bars([1, 2, 4], symbol="A"), make_bars([1, 3, 9], symbol="B")
        b = b.with_frame(b.frame.drop(b.frame.index[1]))
        out = est.returns_matrix([a, make_bars([1, 3, 9], symbol="B")])
        assert out.to_numpy().tolist() == [[1, 2], [1, 2]]
        with pytest.raises(ConfigError):
            est.returns_matrix([a, b])


class TestClosedForms:
    @pytest.mark.parametrize("n", [2, 5, 12])
    def test_unconstrained_solutions(self, n: int) -> None:
        mu, cov = random_problem(n, n)
        bounds = opt.Bounds.uniform(n, *WIDE)
        inv, ones = np.linalg.inv(cov), np.ones(n)
        expected = inv @ ones / (ones @ inv @ ones)
        np.testing.assert_allclose(opt.min_variance(cov, bounds), expected, atol=1e-6)
        tangency = inv @ (mu - 0.005)
        if tangency.sum() > 0:
            w = opt.max_sharpe(mu, cov, 0.005, bounds)
            np.testing.assert_allclose(w, tangency / tangency.sum(), atol=1e-3)
        lam = 6.0
        utility = expected + (inv @ mu - (ones @ inv @ mu) * expected) / lam
        np.testing.assert_allclose(opt.mean_variance(mu, cov, lam, bounds), utility, atol=1e-5)

    def test_two_uncorrelated_assets(self) -> None:
        cov = np.diag([0.04, 0.16])
        b = opt.Bounds.uniform(2)
        np.testing.assert_allclose(opt.min_variance(cov, b), [0.8, 0.2], atol=1e-8)
        np.testing.assert_allclose(opt.risk_parity(cov), [2 / 3, 1 / 3], atol=1e-10)
        np.testing.assert_allclose(
            opt.max_sharpe(np.array([0.1, 0.1]), cov, 0.0, b), [0.8, 0.2], atol=1e-5
        )

    def test_limits_bind(self) -> None:
        cov = np.diag([0.04, 0.16, 0.25])
        w = opt.min_variance(cov, opt.Bounds.uniform(3, 0.1, 0.5))
        assert w[0] == pytest.approx(0.5)
        # The rest splits 0.5 in inverse proportion to variance.
        assert w[1] == pytest.approx(0.5 * (1 / 0.16) / (1 / 0.16 + 1 / 0.25), abs=1e-6)

    def test_impossible_limits(self) -> None:
        for lo, hi in ((0.0, 0.2), (0.5, 1.0), (0.6, 0.4)):
            with pytest.raises(ConfigError):
                opt.optimise("min_variance", np.ones(3), np.eye(3), opt.Bounds.uniform(3, lo, hi))

    def test_max_sharpe_needs_a_positive_excess_return(self) -> None:
        with pytest.raises(ConfigError, match="risk-free"):
            opt.max_sharpe(np.array([0.01, 0.02]), np.eye(2), 0.05, opt.Bounds.uniform(2))


@settings(max_examples=40, deadline=None)
@given(n=st.integers(2, 9), seed_=st.integers(0, 10**6), cap=st.floats(0.6, 1.0))
def test_no_random_portfolio_beats_the_optimum(n: int, seed_: int, cap: float) -> None:
    mu, cov = random_problem(n, seed_)
    bounds = opt.Bounds.uniform(n, 0.0, cap)
    rng = np.random.default_rng(seed_)
    w = rng.dirichlet(np.ones(n) * 0.5, 4000)
    w = w[(w <= cap).all(axis=1)]
    variance = np.einsum("ij,jk,ik->i", w, cov, w)
    ret = w @ mu
    best = opt.min_variance(cov, bounds)
    assert best @ cov @ best <= variance.min() * (1 + 1e-6)
    best = opt.max_sharpe(mu, cov, 0.0, bounds)
    assert mu @ best / np.sqrt(best @ cov @ best) >= (ret / np.sqrt(variance)).max() * (1 - 1e-6)
    best = opt.mean_variance(mu, cov, 5, bounds)
    assert mu @ best - 2.5 * best @ cov @ best >= (ret - 2.5 * variance).max() - 1e-8
    rp = opt.risk_parity(cov)
    shares = rp * (cov @ rp) / (rp @ cov @ rp)
    np.testing.assert_allclose(shares, 1 / n, atol=1e-8)


def test_frontier_is_convex_and_increasing() -> None:
    mu, cov = random_problem(6, 1)
    points = opt.efficient_frontier(mu, cov, opt.Bounds.uniform(6), 30)
    ret = np.array([mu @ w for w in points])
    var = np.array([w @ cov @ w for w in points])
    assert (np.diff(ret) > 0).all()
    assert (np.diff(var) > -1e-12).all()
    assert (np.diff(np.diff(var) / np.diff(ret)) > -1e-6).all()
    assert ret[-1] == pytest.approx(mu.max(), abs=1e-6)


def test_diversification_figures() -> None:
    d = describe_weights(np.array([0.5, 0.5]), np.array([0.1, 0.2]), np.diag([0.04, 0.04]), 0.0)
    assert d["volatility"] == pytest.approx(np.sqrt(0.02))
    assert d["diversification_ratio"] == pytest.approx(np.sqrt(2))
    assert d["effective_assets"] == pytest.approx(2)
    assert d["risk_contributions"] == pytest.approx([0.5, 0.5])


class TestWalkForwardPortfolio:
    def test_weights_only_use_the_past(self) -> None:
        cfg = PortfolioConfig(datasets=[1, 2, 3], lookback=60, bootstrap_samples=0)
        bars: list[Bars] = [random_bars(400, seed=i, symbol=str(i)) for i in range(3)]
        prices = np.column_stack([b.close for b in bars])
        mask = rebalance_mask(bars[0].index, "monthly")
        full, _ = rolling_weights(prices, mask, "min_variance", cfg, 252)
        changed = prices.copy()
        changed[250:] *= np.random.default_rng(0).lognormal(0, 0.2, changed[250:].shape)
        other, _ = rolling_weights(changed, mask, "min_variance", cfg, 252)
        np.testing.assert_array_equal(full[:250], other[:250])
        assert not np.array_equal(full[250:], other[250:], equal_nan=True)

    def test_rebalance_dates_are_the_first_bar_of_the_month(self) -> None:
        idx = pd.bdate_range("2024-01-15", "2024-04-10", tz="UTC")
        dates = idx[rebalance_mask(idx, "monthly")]
        assert [d.strftime("%m-%d") for d in dates] == ["02-01", "03-01", "04-01"]

    @pytest.mark.integration
    def test_full_simulation(self, catalog: Catalog) -> None:
        ids = [catalog.find(s) for s in ("SYNMKT", "SYNBND", "SYNGLD")]
        out = simulate_portfolios(catalog, PortfolioConfig(datasets=ids, start="2020-01-01"))
        assert set(out["results"]) == {"buy_and_hold", *opt.Method.__args__}
        for item in out["results"].values():
            assert len(item["equity"]) == len(out["time"])
            assert max(sum(w) for w in item["weights"]) <= 1 + 3 * 5e-6  # rounded to 5 decimals
        ew = np.array(out["results"]["equal_weight"]["weights"])[5:]
        assert np.abs(ew - 1 / 3).max() < 0.05

    @pytest.mark.integration
    def test_analysis(self, catalog: Catalog) -> None:
        ids = [catalog.find(s) for s in ("USDEUR", "JPYEUR", "GBPEUR", "CHFEUR")]
        out = analyse(catalog, PortfolioConfig(datasets=ids, bootstrap_samples=20, max_weight=0.6))
        mv = out["allocations"]["min_variance"]
        assert (
            mv["volatility"]
            <= min(a["volatility"] for a in out["allocations"].values() if "error" not in a) + 1e-9
        )
        assert mv["sensitivity"]["samples"] == 20
        assert out["frontier"][0]["volatility"] == pytest.approx(mv["volatility"], rel=1e-6)


class TestRiskMeasures:
    normal = np.random.default_rng(0).normal(0.0005, 0.01, 200_000)

    def test_all_var_methods_agree_on_normal_data(self) -> None:
        exact = -(0.0005 + 0.01 * stats.norm.ppf(0.05))
        row = measures.var_table(self.normal)[0]
        for key in ("historical_var", "normal_var", "cornish_fisher_var"):
            assert row[key] == pytest.approx(exact, rel=0.01), key
        exact_cvar = -(0.0005 - 0.01 * stats.norm.pdf(stats.norm.ppf(0.05)) / 0.05)
        assert row["historical_cvar"] == pytest.approx(exact_cvar, rel=0.01)
        assert row["normal_cvar"] == pytest.approx(exact_cvar, rel=0.01)

    def test_cvar_is_at_least_var(self) -> None:
        r = np.random.default_rng(1).standard_t(3, 3000) * 0.01
        for row in measures.var_table(r):
            assert row["historical_cvar"] >= row["historical_var"]

    def test_cornish_fisher_declines_extreme_moments(self) -> None:
        r = np.concatenate([np.random.default_rng(2).normal(0, 0.001, 500), [-0.3]])
        assert measures.cornish_fisher_var(r) is None

    def test_kupiec(self) -> None:
        assert measures.kupiec_test(50, 1000, 0.95)["p_value"] == pytest.approx(1)
        # LR = -2 ln[(0.95^980 0.05^20) / (0.98^980 0.02^20)]
        expected = -2 * (980 * np.log(0.95 / 0.98) + 20 * np.log(0.05 / 0.02))
        out = measures.kupiec_test(20, 1000, 0.95)
        assert out["statistic"] == pytest.approx(expected)
        assert out["p_value"] < 0.001
        assert measures.kupiec_test(0, 100, 0.95)["statistic"] == pytest.approx(-200 * np.log(0.95))

    def test_var_backtest_on_stationary_data(self) -> None:
        out = measures.var_backtest(self.normal[:5000])
        assert out["breaches"] == pytest.approx(out["expected"], rel=0.2)
        assert out["p_value"] > 0.01

    def test_decomposition_adds_up(self) -> None:
        _, cov = random_problem(5, 3)
        w = np.array([0.3, 0.2, 0.4, -0.1, 0.2])
        rows = measures.risk_decomposition(w, cov)
        vol = np.sqrt(w @ cov @ w)
        assert sum(r["contribution"] for r in rows) == pytest.approx(vol)
        assert sum(r["share"] for r in rows) == pytest.approx(1)
        assert sum(r["component_var"] for r in rows) == pytest.approx(vol * stats.norm.ppf(0.95))

    def test_concentration(self) -> None:
        out = measures.concentration(np.array([0.5, 0.3, 0.2]))
        assert out["hhi"] == pytest.approx(0.38)
        assert out["effective_assets"] == pytest.approx(1 / 0.38)

    def test_scenarios(self) -> None:
        assert scenarios.shock_loss(np.array([0.6, 0.4]), np.array([-0.1, 0.05])) == pytest.approx(
            -0.04
        )
        cov = np.array([[0.04, 0.0], [0.0, 0.04]])
        full = scenarios.stressed_covariance(cov, 2.0, 1.0)
        np.testing.assert_allclose(full, np.full((2, 2), 0.16), rtol=1e-6)

    def test_worst_window(self) -> None:
        idx = pd.date_range("2024-01-01", periods=4, tz="UTC")
        r = pd.DataFrame({"A": [0.1, -0.2, -0.1, 0.3]}, index=idx)
        out = scenarios.worst_windows(r, np.array([1.0]), (1, 2))
        assert out[0]["loss"] == pytest.approx(-0.2)
        assert out[1]["loss"] == pytest.approx(0.8 * 0.9 - 1)
        assert out[1]["start"].startswith("2024-01-02")

    def test_limits(self) -> None:
        rows = {
            r["id"]: r["status"]
            for r in evaluate(
                RiskLimits(max_position=0.4, max_drawdown=0.2, target_volatility=0.1),
                {"max_position": 0.5, "max_drawdown": -0.17, "target_volatility": 0.05},
            )
        }
        assert rows == {
            "max_position": "breach",
            "max_drawdown": "warning",
            "target_volatility": "ok",
        }

    @pytest.mark.integration
    def test_service(self, catalog: Catalog) -> None:
        a, b = catalog.find("SYNMKT"), catalog.find("SYNBND")
        out = analyse_risk(catalog, RiskConfig(weights={a: 0.6, b: 0.4}, shocks={a: -0.2}))
        assert out["scenarios"]["shock"]["pnl"] == pytest.approx(-0.12)
        assert sum(d["share"] for d in out["decomposition"]) == pytest.approx(1)
        assert len(out["series"]["time"]) == len(out["series"]["drawdown"]) == out["observations"]


class TestMonteCarlo:
    r = np.random.default_rng(0).normal(0.0005, 0.01, 1500)

    @pytest.mark.parametrize("method", METHODS)
    def test_mean_terminal_wealth_matches_theory(self, method: str) -> None:
        cfg = MonteCarloConfig(methods=[method], horizon=50, paths=40_000, distribution="normal")
        out = simulate_returns(self.r, 252, cfg)["results"][0]
        if method == "historical":
            windows = np.lib.stride_tricks.sliding_window_view(1 + self.r, 50).prod(axis=1)
            expected = windows.mean() - 1
        elif method == "block_bootstrap":
            expected = (1 + self.r.mean()) ** 50 - 1  # blocks of independent data
        else:
            expected = (1 + self.r.mean()) ** 50 - 1
        error = 4 * 0.01 * np.sqrt(50) / np.sqrt(40_000)
        slack = 0.003 if method == "block_bootstrap" else 0  # sample autocorrelation of the history
        assert out["mean_return"] == pytest.approx(expected, abs=error + slack)

    def test_percentiles_are_ordered_and_reproducible(self) -> None:
        cfg = MonteCarloConfig(horizon=60, paths=1000)
        a, b = simulate_returns(self.r, 252, cfg), simulate_returns(self.r, 252, cfg)
        assert a == b
        for item in a["results"]:
            for key in ("terminal", "total_return", "max_drawdown"):
                values = [item[key][f"p{p}"] for p in (5, 25, 50, 75, 95)]
                assert values == sorted(values)
        other = simulate_returns(self.r, 252, cfg.model_copy(update={"seed": 1}))
        assert other["results"][0]["terminal"] != a["results"][0]["terminal"]

    def test_a_method_does_not_depend_on_which_others_run(self) -> None:
        both = simulate_returns(self.r, 252, MonteCarloConfig(horizon=30, paths=500))["results"][1]
        alone = simulate_returns(
            self.r, 252, MonteCarloConfig(methods=["block_bootstrap"], horizon=30, paths=500)
        )
        assert alone["results"][0] == both

    def test_blocks_keep_autocorrelation_and_iid_does_not(self) -> None:
        rng = np.random.default_rng(3)
        x = np.zeros(4000)
        for i in range(1, 4000):
            x[i] = 0.6 * x[i - 1] + rng.normal(0, 0.005)

        def lag1(m: np.ndarray) -> float:
            return float(np.corrcoef(m[:, :-1].ravel(), m[:, 1:].ravel())[0, 1])

        assert abs(lag1(draw(x, "bootstrap", 500, 200, rng))) < 0.02
        # A share 1/20 of neighbours straddles two blocks, so 0.6 becomes about 0.57.
        assert lag1(draw(x, "block_bootstrap", 500, 200, rng, block=20)) == pytest.approx(
            0.57, abs=0.03
        )

    def test_historical_paths_are_real_stretches(self) -> None:
        paths = draw(self.r, "historical", 20, 40, np.random.default_rng(0))
        text = self.r.tobytes()
        assert all(p.tobytes() in text for p in paths)

    def test_student_t_recovers_its_parameters(self) -> None:
        sample = 0.001 + 0.01 * np.random.default_rng(4).standard_t(10, 200_000)
        df, loc, scale = fit_student_t(sample)
        assert df == pytest.approx(10, rel=0.1)
        assert scale == pytest.approx(0.01, rel=0.03)
        assert loc == pytest.approx(0.001, abs=3e-4)

    def test_student_t_keeps_mean_and_volatility_of_a_strategy_that_is_often_flat(self) -> None:
        rng = np.random.default_rng(1)
        r = 0.0003 + 0.008 * rng.standard_t(5, 4000) / np.sqrt(5 / 3)
        r[rng.random(4000) < 0.3] = 0
        df, loc, scale = fit_student_t(r)
        assert loc == pytest.approx(r.mean())
        assert scale * np.sqrt(df / (df - 2)) == pytest.approx(r.std(ddof=1))
        sim = draw(r, "parametric", 2000, 250, rng, distribution="student_t")
        assert sim.std() == pytest.approx(r.std(), rel=0.03)

    def test_thin_tails_become_almost_normal(self) -> None:
        df, _, _ = fit_student_t(np.random.default_rng(0).uniform(-1, 1, 500))
        assert df == 200

    def test_scenarios_move_results_in_the_expected_direction(self) -> None:
        cfg = MonteCarloConfig(
            methods=["bootstrap"],
            horizon=120,
            paths=4000,
            scenarios=[
                Scenario(),
                Scenario(name="Low drift", drift_shift=-0.1),
                Scenario(name="High vol", volatility_multiplier=2),
            ],
        )
        base, drift, vol = simulate_returns(self.r, 252, cfg)["results"]
        assert drift["probability_of_loss"] > base["probability_of_loss"]
        assert vol["max_drawdown"]["p50"] < 1.6 * base["max_drawdown"]["p50"]

    def test_short_history(self) -> None:
        out = simulate_returns(self.r[:100], 252, MonteCarloConfig(horizon=200, paths=200))
        assert "error" in next(x for x in out["results"] if x["method"] == "historical")
        with pytest.raises(ConfigError):
            simulate_returns(self.r[:10], 252, MonteCarloConfig())
