"""Sweeps, holdout, walk-forward, overfitting statistics and robustness tests."""

from __future__ import annotations

from itertools import pairwise

import numpy as np
import pytest

from qrp.backtest.config import BacktestConfig, Costs
from qrp.backtest.runner import MarketData, load_market, run_backtest
from qrp.config import Settings
from qrp.core.errors import ConfigError
from qrp.data.bundled import seed
from qrp.data.catalog import Catalog
from qrp.db.session import Database
from qrp.strategies.registry import StrategyRef
from qrp.validation import sweep, walkforward
from qrp.validation.overfitting import probability_of_overfitting
from qrp.validation.robustness import RobustnessConfig, run_robustness, sharpe_difference

GRID = {"fast": [10.0, 30.0, 60.0], "slow": [50.0, 100.0, 200.0]}


@pytest.fixture(scope="module")
def catalog(tmp_path_factory) -> Catalog:
    c = Catalog(Database(Settings(data_dir=tmp_path_factory.mktemp("data"))))
    seed(c)
    return c


@pytest.fixture(scope="module")
def base(catalog: Catalog) -> BacktestConfig:
    return BacktestConfig(
        datasets=[catalog.find("SYNMKT")],
        start="2012-01-01",
        strategy=StrategyRef(id="ma_crossover", params={"fast": 30, "slow": 100}),
    )


def scramble_after(catalog: Catalog, base: BacktestConfig, date: str) -> MarketData:
    """Same data up to `date`, unrelated prices after it."""
    market = load_market(catalog, base)
    bars = market.bars[0]
    frame = bars.frame.copy()
    later = frame.index >= date
    factor = np.exp(np.cumsum(np.random.default_rng(0).normal(0, 0.03, later.sum())))
    for col in ("open", "high", "low", "close"):
        frame.loc[later, col] = frame.loc[later, col].to_numpy() * factor
    return MarketData([bars.with_frame(frame)], market.quality)


class TestSweep:
    def test_each_cell_equals_a_single_backtest(
        self, catalog: Catalog, base: BacktestConfig
    ) -> None:
        out = sweep.run_sweep(catalog, sweep.SweepConfig(backtest=base, grid=GRID))
        assert len(out["rows"]) == 8
        assert out["invalid"][0]["params"] == {"fast": 60, "slow": 50}
        for row in out["rows"][::3]:
            single = run_backtest(
                catalog,
                base.model_copy(update={"strategy": base.strategy.with_params(row["params"])}),
            )
            for key in ("sharpe", "cagr", "max_drawdown", "total_return"):
                assert row[key] == pytest.approx(single.metrics[key]["value"]), key
        assert out["best"]["sharpe"] == max(r["sharpe"] for r in out["rows"])

    def test_heatmap_orientation(self, catalog: Catalog, base: BacktestConfig) -> None:
        out = sweep.run_sweep(catalog, sweep.SweepConfig(backtest=base, grid=GRID))
        heat = out["heatmap"]
        cell = next(r for r in out["rows"] if r["params"] == {"fast": 10, "slow": 200})
        assert heat["values"][heat["y"].index(200)][heat["x"].index(10)] == cell["sharpe"]
        assert heat["values"][heat["y"].index(50)][heat["x"].index(60)] is None

    def test_limits(self, base: BacktestConfig) -> None:
        with pytest.raises(ValueError, match="exceed"):
            sweep.SweepConfig(
                backtest=base, grid={"fast": list(range(1, 40)), "slow": list(range(50, 90))}
            )


class TestHoldout:
    def test_selection_ignores_the_future(
        self, catalog: Catalog, base: BacktestConfig, monkeypatch
    ) -> None:
        cfg = sweep.HoldoutConfig(backtest=base, grid=GRID, split="2019-01-01")
        honest = sweep.run_holdout(catalog, cfg)
        altered = scramble_after(catalog, base, "2019-01-01")
        monkeypatch.setattr(sweep, "load_market", lambda *_: altered)
        other = sweep.run_holdout(catalog, cfg)
        assert other["in_sample"]["rows"] == honest["in_sample"]["rows"]
        assert other["selected_params"] == honest["selected_params"]
        assert (
            other["out_of_sample"]["metrics"]["sharpe"]
            != honest["out_of_sample"]["metrics"]["sharpe"]
        )

    def test_periods_do_not_overlap(self, catalog: Catalog, base: BacktestConfig) -> None:
        out = sweep.run_holdout(
            catalog, sweep.HoldoutConfig(backtest=base, grid=GRID, split="2019-01-01")
        )
        assert out["in_sample"]["end"] < "2019-01-01" <= out["out_of_sample"]["start"]

    def test_split_must_be_inside(self, catalog: Catalog, base: BacktestConfig) -> None:
        with pytest.raises(ConfigError):
            sweep.run_holdout(
                catalog, sweep.HoldoutConfig(backtest=base, grid=GRID, split="2011-01-01")
            )


class TestWalkForward:
    def test_folds(self) -> None:
        assert walkforward.folds(100, 10, 30, 20, "rolling") == [
            (10, 40, 60),
            (30, 60, 80),
            (50, 80, 100),
        ]
        assert walkforward.folds(95, 10, 30, 20, "anchored") == [
            (10, 40, 60),
            (10, 60, 80),
            (10, 80, 95),
        ]

    def test_a_fold_never_uses_its_test_data(
        self, catalog: Catalog, base: BacktestConfig, monkeypatch
    ) -> None:
        cfg = walkforward.WalkForwardConfig(backtest=base, grid=GRID, train_bars=700, test_bars=300)
        honest = walkforward.run_walk_forward(catalog, cfg)
        k = 4
        cut = honest["folds"][k]["test_start"]
        altered = scramble_after(catalog, base, cut)
        real = sweep.prepare
        monkeypatch.setattr(
            walkforward, "prepare", lambda c, b, combos: real(c, b, combos, altered)
        )
        other = walkforward.run_walk_forward(catalog, cfg)
        assert [f["params"] for f in other["folds"][: k + 1]] == [
            f["params"] for f in honest["folds"][: k + 1]
        ]
        assert other["folds"][k]["in_sample"] == honest["folds"][k]["in_sample"]
        assert other["folds"][k]["out_of_sample"] != honest["folds"][k]["out_of_sample"]

    def test_stitched_result_covers_every_test_window_once(
        self, catalog: Catalog, base: BacktestConfig
    ) -> None:
        cfg = walkforward.WalkForwardConfig(backtest=base, grid=GRID, train_bars=700, test_bars=300)
        out = walkforward.run_walk_forward(catalog, cfg)
        folds = out["folds"]
        assert out["result"]["start"] == folds[0]["test_start"]
        assert out["result"]["end"] == folds[-1]["test_end"]
        for a, b in pairwise(folds):
            assert a["test_end"] < b["test_start"]
            assert b["train_start"] < b["test_start"]


class TestOverfitting:
    rng = np.random.default_rng(0)

    def test_noise_gives_about_one_half(self) -> None:
        values = [
            probability_of_overfitting(
                np.random.default_rng(i).normal(0, 0.01, (30, 1200)), 252, blocks=8
            )["pbo"]
            for i in range(40)
        ]
        assert np.mean(values) == pytest.approx(0.5, abs=0.12)

    def test_a_real_edge_gives_a_low_value(self) -> None:
        r = self.rng.normal(0, 0.01, (30, 2400))
        r[7] += 0.002
        assert probability_of_overfitting(r, 252)["pbo"] < 0.02

    def test_too_little_data(self) -> None:
        assert probability_of_overfitting(np.zeros((3, 50)), 252) is None


class TestRobustness:
    def test_report(self, catalog: Catalog, base: BacktestConfig) -> None:
        cfg = RobustnessConfig(backtest=base, noise_draws=5, random_draws=40, bootstrap_draws=200)
        out = run_robustness(catalog, cfg)
        by_cost = [c["total_return"] for c in out["costs"]]
        assert by_cost == sorted(by_cost, reverse=True)
        assert out["costs"][1]["sharpe"] == out["delays"][0]["sharpe"] == out["base"]["sharpe"]
        assert 0 < out["random_timing"]["p_value"] <= 1
        assert (
            out["best_trades_removed"][1]["net_profit"]
            < out["best_trades_removed"][0]["net_profit"]
        )
        assert len(out["periods"]) == 4
        assert run_robustness(catalog, cfg) == out

    def test_confidence_interval_of_identical_series_is_zero(self) -> None:
        r = np.random.default_rng(0).normal(0.0005, 0.01, 500)
        out = sharpe_difference(r, r, 252, 0, 200, 10, 0)
        assert out["ci_low"] == out["ci_high"] == 0

    def test_a_large_difference_is_detected(self) -> None:
        rng = np.random.default_rng(1)
        b = rng.normal(0, 0.01, 3000)
        out = sharpe_difference(b + 0.002, b, 252, 0, 400, 10, 0)
        assert out["ci_low"] > 0


class TestSensitivityToInputs:
    """Changing an input must change the result: nothing is cached across configurations."""

    def test_period_costs_frequency_and_dataset(
        self, catalog: Catalog, base: BacktestConfig
    ) -> None:
        def total(**kwargs) -> float:
            return run_backtest(catalog, base.model_copy(update=kwargs)).metrics["total_return"][
                "value"
            ]

        from qrp.core.types import Frequency

        reference = total()
        others = [
            total(end="2020-01-01"),
            total(costs=Costs(commission_bps=20, slippage_bps=20)),
            total(
                frequency=Frequency.WEEK_1,
                strategy=StrategyRef(id="ma_crossover", params={"fast": 6, "slow": 20}),
            ),
            total(datasets=[catalog.find("SYNTEC")]),
        ]
        assert total() == reference
        assert len({reference, *others}) == 5
