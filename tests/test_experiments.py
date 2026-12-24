"""Experiments are recorded in full, repeat exactly, and refuse misleading comparisons."""

from __future__ import annotations

import pytest

from qrp.config import Settings
from qrp.core.errors import ConfigError, NotFoundError
from qrp.data.bundled import seed
from qrp.data.catalog import Catalog
from qrp.db.session import Database
from qrp.experiments.runs import RUNS
from qrp.experiments.tracking import ExperimentStore


@pytest.fixture(scope="module")
def store(tmp_path_factory) -> ExperimentStore:
    db = Database(Settings(data_dir=tmp_path_factory.mktemp("data")))
    catalog = Catalog(db)
    seed(catalog)
    return ExperimentStore(db, catalog)


def config(store: ExperimentStore, symbol: str = "SYNMKT", **kwargs) -> dict:
    return {
        "datasets": [store.catalog.find(symbol)],
        "start": "2015-01-01",
        "strategy": {"id": "ma_crossover", "params": {"fast": 20, "slow": 100}},
        **kwargs,
    }


def all_configs(store: ExperimentStore) -> dict[str, dict]:
    bt = config(store)
    ids = [store.catalog.find(s) for s in ("SYNMKT", "SYNBND", "SYNGLD")]
    grid = {"fast": [10, 20], "slow": [50, 100]}
    return {
        "backtest": bt,
        "sweep": {"backtest": bt, "grid": grid},
        "holdout": {"backtest": bt, "grid": grid, "split": "2020-01-01"},
        "walk_forward": {"backtest": bt, "grid": grid, "train_bars": 700, "test_bars": 300},
        "robustness": {
            "backtest": bt,
            "noise_draws": 3,
            "random_draws": 10,
            "bootstrap_draws": 100,
        },
        "portfolio": {"datasets": ids, "start": "2018-01-01", "schedule": "quarterly"},
        "risk": {"weights": {str(ids[0]): 0.6, str(ids[1]): 0.4}},
        "monte_carlo": {"backtest": bt, "simulation": {"paths": 300, "horizon": 60}},
        "ml": {"dataset": ids[0], "models": ["random_forest"], "folds": 2},
    }


@pytest.mark.parametrize("kind", list(RUNS))
def test_every_kind_is_recorded_and_reproduces_exactly(store: ExperimentStore, kind: str) -> None:
    saved = store.save(
        kind, all_configs(store)[kind], name=f"{kind} run", hypothesis="h", tags=["Test", "test "]
    )
    assert saved["tags"] == ["test"]
    for key in (
        "name",
        "hypothesis",
        "config",
        "data",
        "metrics",
        "result",
        "created_at",
        "code_version",
        "environment",
        "config_hash",
    ):
        assert saved[key], key
    assert saved["data"][0]["content_hash"]
    again = store.reproduce(saved["id"])
    assert again["identical"], again["differences"]


class TestComparison:
    def save(self, store: ExperimentStore, **kwargs) -> int:
        return store.save("backtest", config(store, **kwargs), name="x")["id"]

    def fields(self, store: ExperimentStore, a: int, b: int) -> dict[str, str]:
        out = store.compare([a, b])
        assert out["comparable"] == (not any(i["severity"] == "blocking" for i in out["issues"]))
        return {i["field"]: i["severity"] for i in out["issues"]}

    def test_only_the_strategy_differs(self, store: ExperimentStore) -> None:
        a = self.save(store)
        b = self.save(store, strategy={"id": "buy_and_hold"})
        assert self.fields(store, a, b) == {}
        assert set(store.compare([a, b])["equity"]) == {str(a), str(b)}

    @pytest.mark.parametrize(
        ("change", "field", "severity"),
        [
            ({"start": "2016-01-01"}, "period", "blocking"),
            ({"costs": {"commission_bps": 5}}, "costs", "blocking"),
            ({"execution": "next_close"}, "execution", "blocking"),
            ({"symbol": "SYNTEC"}, "assets", "blocking"),
            ({"frequency": "1w", "strategy": {"id": "buy_and_hold"}}, "frequency", "blocking"),
            ({"risk_free_rate": 0.02}, "risk_free_rate", "caution"),
            ({"initial_capital": 5000}, "initial_capital", "caution"),
        ],
    )
    def test_differences_are_reported(
        self, store: ExperimentStore, change: dict, field: str, severity: str
    ) -> None:
        assert self.fields(store, self.save(store), self.save(store, **change))[field] == severity

    def test_real_against_synthetic(self, store: ExperimentStore) -> None:
        a = self.save(store, execution="next_close")
        b = self.save(store, symbol="EURUSD", execution="next_close")
        assert self.fields(store, a, b)["origin"] == "blocking"

    def test_needs_two(self, store: ExperimentStore) -> None:
        with pytest.raises(ConfigError):
            store.compare([1, 1])


def test_filters_update_export_and_delete(store: ExperimentStore) -> None:
    item = store.save("backtest", config(store), name="=Findable", tags=["alpha"])
    assert [r["id"] for r in store.search(search="findable")] == [item["id"]]
    assert item["id"] in [r["id"] for r in store.search(tag="alpha", kind="backtest")]
    assert store.update(item["id"], notes="n", tags=["beta"])["tags"] == ["beta"]
    text = store.export_csv()
    assert "'=Findable" in text  # not executable as a spreadsheet formula
    assert "result" not in store.search()[0]
    store.delete(item["id"])
    with pytest.raises(NotFoundError):
        store.get(item["id"])
