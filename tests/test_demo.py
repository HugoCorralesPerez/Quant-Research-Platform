"""The published EUR/USD study: checked against a separate calculation and pinned to its figures."""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import pytest

from qrp.config import REPO_ROOT, Settings
from qrp.experiments.runs import RUNS
from qrp.research.study import run_study
from qrp.services import Services

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def services(tmp_path_factory: pytest.TempPathFactory) -> Services:
    s = Services(Settings(data_dir=tmp_path_factory.mktemp("demo")))
    s.seed()
    return s


def load_script(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_engine_agrees_with_an_independent_calculation(services: Services) -> None:
    check = load_script(REPO_ROOT / "scripts" / "verify_demo.py")
    days, prices = check.read_prices()
    years = (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days / 365.25
    own = check.metrics(check.simulate(prices), years)
    study = services.study_from_file()
    result, _ = RUNS["backtest"].execute(services.catalog, study.backtest)
    for name, value in own.items():
        assert result["metrics"][name]["value"] == pytest.approx(value, abs=1e-10), name


def test_published_study_is_reproduced(services: Services) -> None:
    out = run_study(
        services.catalog,
        services.experiments,
        services.investigations,
        services.reports,
        services.study_from_file(),
    )
    assert out["verdict"] == "not supported"
    assert {c["id"]: c["met"] for c in out["criteria"]} == {
        "a": False,
        "b": False,
        "c": False,
        "d": True,
        "e": True,
    }
    full = services.experiments.get(out["experiment_ids"][0])["metrics"]
    assert full["total_return"] == pytest.approx(0.071712, abs=1e-6)
    assert full["sharpe"] == pytest.approx(0.071192, abs=1e-6)
    assert full["max_drawdown"] == pytest.approx(-0.290544, abs=1e-6)
    assert full["total_trades"] == 22
    assert services.reports.path(out["report_id"], "html").stat().st_size > 1_000_000
