"""Leakage controls first, then predictive behaviour on data whose answer is known."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from qrp.config import Settings
from qrp.core.errors import ConfigError
from qrp.data.bundled import seed
from qrp.data.catalog import Catalog
from qrp.data.quality import assess
from qrp.data.sources import synthetic
from qrp.db.session import Database
from qrp.ml import features as ft
from qrp.ml import lab
from qrp.ml.lab import MLConfig, build_model, diebold_mariano, make_dataset, run_ml, score
from qrp.ml.splits import make_plan
from tests.conftest import make_bars, random_bars

FAST = {"models": ["linear"], "folds": 3}


@pytest.fixture(scope="module")
def catalog(tmp_path_factory) -> Catalog:
    c = Catalog(Database(Settings(data_dir=tmp_path_factory.mktemp("data"))))
    seed(c)
    return c


def register(catalog: Catalog, bars) -> int:
    item = synthetic.generate()[0]
    item.bars = bars
    return catalog.register(item, assess(bars))[0]


class TestSplits:
    @pytest.mark.parametrize("horizon", [1, 5, 21])
    @pytest.mark.parametrize("mode", ["expanding", "rolling"])
    def test_no_training_label_reaches_the_evaluation_window(self, horizon: int, mode: str) -> None:
        plan = make_plan(2000, horizon, n_folds=5, mode=mode, embargo=3)
        for fold in plan.folds:
            assert fold.train.max() + horizon + 3 < fold.valid.min()
            assert (np.diff(fold.train) == 1).all()
        assert plan.development.max() + horizon + 3 < plan.test.min()
        # Models are chosen on validation scores, so those labels must not reach the test set either.
        assert plan.folds[-1].valid.max() + horizon + 3 < plan.test.min()

    def test_validation_windows_are_consecutive_and_disjoint(self) -> None:
        plan = make_plan(2000, 5, n_folds=4)
        joined = np.concatenate([f.valid for f in plan.folds])
        assert (np.diff(joined) == 1).all()

    def test_too_little_data(self) -> None:
        with pytest.raises(ConfigError):
            make_plan(300, 21, n_folds=10)


class TestFeaturesAndLabels:
    @pytest.mark.parametrize("name", list(ft.FEATURES))
    def test_features_are_causal(self, name: str) -> None:
        bars = random_bars(400, seed=4)
        full = ft.build_features(bars, [name])
        for cut in (280, 399):
            pd.testing.assert_frame_equal(
                ft.build_features(bars.head(cut), [name]), full.iloc[:cut], rtol=1e-7, atol=1e-12
            )

    def test_labels_by_hand(self) -> None:
        bars = make_bars([100, 110, 99, 120], ppy=100)
        y = ft.forward_return(bars, 2)
        assert y.iloc[0] == pytest.approx(np.log(99 / 100))
        assert y.iloc[-2:].isna().all()
        v = ft.forward_volatility(bars, 2)
        assert v.iloc[0] == pytest.approx(np.sqrt((np.log(1.1) ** 2 + np.log(0.9) ** 2) / 2 * 100))

    def test_trailing_and_forward_volatility_are_the_same_estimator(self) -> None:
        bars = random_bars(100)
        pd.testing.assert_series_equal(
            ft.trailing_volatility(bars, 5).iloc[5:],
            ft.forward_volatility(bars, 5).shift(5).iloc[5:],
            check_names=False,
            check_freq=False,
        )


class TestLeakage:
    def test_scaler_and_selector_only_see_training_rows(self) -> None:
        bars = random_bars(900, seed=1)
        cfg = MLConfig(dataset=1, task="regression", select_k=3)
        x, y = make_dataset(bars, cfg)
        plan = make_plan(len(x), cfg.horizon, n_folds=3)
        fold = plan.folds[0]
        model = build_model("linear", "regression", 3, 0).fit(
            x.iloc[fold.train], y.iloc[fold.train]
        )
        np.testing.assert_allclose(model.named_steps["scale"].mean_, x.iloc[fold.train].mean())

    def test_validation_scores_do_not_depend_on_the_test_period(self, catalog: Catalog) -> None:
        bars = random_bars(1500, seed=2)
        cfg = MLConfig(dataset=register(catalog, bars), task="regression", trade=False, **FAST)
        honest = run_ml(catalog, cfg)
        frame = bars.frame.copy()
        later = frame.index >= honest["plan"]["test_start"]
        for col in ("open", "high", "low", "close"):
            frame.loc[later, col] *= np.exp(
                np.cumsum(np.random.default_rng(0).normal(0, 0.05, later.sum()))
            )
        other = run_ml(
            catalog, cfg.model_copy(update={"dataset": register(catalog, bars.with_frame(frame))})
        )
        assert other["validation"] == honest["validation"]
        assert other["test"] != honest["test"]


class TestKnownAnswers:
    def test_random_walk_has_no_predictable_direction(self, catalog: Catalog) -> None:
        cfg = MLConfig(
            dataset=register(catalog, random_bars(3000, seed=8, start="2012-01-01")),
            task="classification",
            trade=False,
            **FAST,
        )
        out = run_ml(catalog, cfg)
        assert out["test"]["linear"]["auc"] == pytest.approx(0.5, abs=0.08)
        assert not out["significance"]["beats_reference"]

    def test_a_planted_signal_is_found(self, catalog: Catalog) -> None:
        rng = np.random.default_rng(3)
        r = np.zeros(3000)
        for t in range(1, 3000):
            r[t] = 0.5 * r[t - 1] + rng.normal(0, 0.01)
        bars = make_bars(100 * np.exp(np.cumsum(r)), start="2012-01-01")
        cfg = MLConfig(
            dataset=register(catalog, bars), task="regression", horizon=1, trade=False, **FAST
        )
        out = run_ml(catalog, cfg)
        assert out["significance"]["beats_reference"]
        # The best possible R² for this process is 0.25.
        assert out["test"]["linear"]["r2_oos"] == pytest.approx(0.25, abs=0.06)
        assert out["importance"][0]["feature"] == "ret_1"

    def test_volatility_clusters_are_predictable(self, catalog: Catalog) -> None:
        out = run_ml(
            catalog, MLConfig(dataset=catalog.find("SYNMKT"), task="volatility", horizon=21, **FAST)
        )
        assert out["test"]["ewma"]["r2_oos"] > 0.1
        regimes = out["regimes"]["regimes"]
        assert (
            regimes[-1]["test"]["next_volatility_annual"]
            > regimes[0]["test"]["next_volatility_annual"]
        )

    def test_trading_is_separate_and_runs_on_the_test_period_only(self, catalog: Catalog) -> None:
        out = run_ml(catalog, MLConfig(dataset=catalog.find("SYNMKT"), **FAST))
        assert out["trading"]["start"] == out["plan"]["test_start"]
        assert out["trading"]["metrics"]["total_commission"]["value"] >= 0
        assert run_ml(catalog, MLConfig(dataset=catalog.find("SYNMKT"), **FAST)) == out


class TestScores:
    def test_perfect_and_useless_forecasts(self) -> None:
        y = np.array([0.01, -0.02, 0.03, -0.01])
        assert score("regression", y, y, np.zeros(4))["r2_oos"] == 1
        assert score("regression", y, np.zeros(4), np.zeros(4))["r2_oos"] == 0
        labels = np.array([1.0, 0, 1, 0])
        assert score("classification", labels, np.array([0.9, 0.1, 0.8, 0.2]), labels)["auc"] == 1
        assert score("volatility", np.log(y**2), np.log(y**2), np.zeros(4))[
            "qlike"
        ] == pytest.approx(0)

    def test_diebold_mariano_keeps_its_size_with_overlapping_errors(self) -> None:
        """Under equal accuracy it must reject about 5 % of the time, even with dependent losses."""
        rng = np.random.default_rng(0)
        kernel = np.ones(5)
        rejections = 0
        for _ in range(400):
            d = np.convolve(rng.normal(size=1004), kernel, "valid")
            p = diebold_mariano(d, np.zeros(1000), 5)["p_value"]
            rejections += p < 0.05
        assert 0.02 < rejections / 400 < 0.12

    def test_configuration_checks(self) -> None:
        with pytest.raises(ValueError, match="select_k"):
            MLConfig(dataset=1, features=["ret_1"], select_k=3)
        assert lab.PRIMARY["classification"][0] == "log_loss"  # never accuracy
