"""API behaviour: contracts, error messages, protections and the complete workflow."""

from __future__ import annotations

import io
import json
from collections.abc import Iterator

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from qrp.api.app import create_app
from qrp.services import get_services

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture(scope="module")
def ids(client: TestClient) -> dict[str, int]:
    return {
        d["symbol"]: d["version_id"]
        for d in client.get("/api/datasets").json()
        if d["frequency"] == "1d"
    }


def crossover(ids: dict[str, int], symbol: str = "SYNMKT", **extra) -> dict:
    return {
        "datasets": [ids[symbol]],
        "start": "2014-01-01",
        "strategy": {"id": "ma_crossover", "params": {"fast": 20, "slow": 100}},
        **extra,
    }


class TestBasics:
    def test_starts_with_data(self, client: TestClient) -> None:
        out = client.get("/api/overview").json()
        assert out["datasets"]["total"] == 22
        assert out["datasets"]["by_origin"] == {"real": 12 + 3, "synthetic": 7}
        assert client.get("/api/system").json()["status"] == "ok"

    def test_reference_describes_everything(self, client: TestClient) -> None:
        ref = client.get("/api/reference").json()
        assert {"sharpe", "sortino", "max_drawdown"} <= set(ref["metrics"])
        assert all(i["formula"] for i in ref["indicators"])

    def test_errors_are_readable(self, client: TestClient, ids: dict[str, int]) -> None:
        assert client.get("/api/datasets/9999").status_code == 404
        assert client.get("/api/nothing").status_code == 404
        bad = client.post(
            "/api/runs/backtest",
            json={"config": {"datasets": [ids["SYNMKT"]], "initial_capital": -1}},
        )
        assert bad.status_code == 422
        assert "initial_capital" in bad.json()["detail"]
        swapped = client.post(
            "/api/runs/backtest",
            json={
                "config": {
                    **crossover(ids),
                    "strategy": {"id": "ma_crossover", "params": {"fast": 100, "slow": 20}},
                }
            },
        )
        assert swapped.status_code == 422
        gate = client.post(
            "/api/runs/backtest",
            json={"config": {"datasets": [ids["WTI"]], "execution": "next_close"}},
        )
        assert gate.status_code == 409
        assert "quality" in gate.json()["detail"]

    def test_interface_paths_cannot_escape(self, client: TestClient) -> None:
        text = client.get("/..%2f..%2fpyproject.toml").text
        assert "quant-research-platform" not in text


class TestProtection:
    def test_other_sites_cannot_post(self, client: TestClient) -> None:
        body = {"title": "x"}
        assert (
            client.post(
                "/api/investigations", json=body, headers={"Origin": "https://evil.example"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/investigations", json=body, headers={"Sec-Fetch-Site": "cross-site"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/investigations", json=body, headers={"Origin": "http://localhost:8000"}
            ).status_code
            == 201
        )

    def test_the_page_can_post_from_any_port_it_is_served_on(self, client: TestClient) -> None:
        def post(origin: str, host: str) -> int:
            headers = {"Origin": origin, "Host": host}
            return client.post(
                "/api/investigations", json={"title": "x"}, headers=headers
            ).status_code

        assert post("http://127.0.0.1:9123", "127.0.0.1:9123") == 201
        assert post("http://localhost:9123", "localhost:9123") == 201
        assert post("http://localhost:3000", "localhost:9123") == 403
        assert post("http://attacker.example:9123", "attacker.example:9123") == 400

    def test_unknown_host_names_are_rejected(self, client: TestClient) -> None:
        assert client.get("/api/system", headers={"Host": "attacker.example"}).status_code == 400

    def test_headers(self, client: TestClient) -> None:
        headers = client.get("/api/system").headers
        assert headers["x-content-type-options"] == "nosniff"
        assert "script-src 'self'" in headers["content-security-policy"]


class TestData:
    def csv(self, n: int = 60) -> bytes:
        rng = np.random.default_rng(0)
        close = 50 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
        frame = pd.DataFrame(
            {
                "Date": pd.bdate_range("2021-01-04", periods=n).strftime("%Y-%m-%d"),
                "Open": close * 0.999,
                "High": close * 1.01,
                "Low": close * 0.99,
                "Close": close,
                "Volume": 1000,
            }
        )
        return frame.to_csv(index=False).encode()

    def test_preview_then_import(self, client: TestClient) -> None:
        files = {"file": ("prices.csv", self.csv(), "text/csv")}
        preview = client.post("/api/datasets/preview", files=files).json()
        assert preview["usable_rows"] == 60
        assert preview["median_gap_hours"] == 24
        before = len(client.get("/api/datasets").json())
        form = {
            "symbol": "acme",
            "frequency": "1d",
            "asset_class": "equity",
            "currency": "usd",
            "price_basis": "split_adjusted",
            "source_note": "made for a test",
        }
        done = client.post("/api/datasets/import", files=files, data=form).json()
        assert done["dataset"]["symbol"] == "ACME"
        assert done["dataset"]["origin"] == "user"
        again = client.post("/api/datasets/import", files=files, data=form).json()
        assert not again["created"]
        assert len(client.get("/api/datasets").json()) == before + 1
        assert client.delete(f"/api/datasets/{done['dataset']['dataset_id']}").status_code == 204

    def test_bad_file(self, client: TestClient) -> None:
        r = client.post(
            "/api/datasets/preview", files={"file": ("x.csv", b"hello\nworld", "text/csv")}
        )
        assert r.status_code == 422

    def test_chart_indicators_are_complete_inside_the_range(
        self, client: TestClient, ids: dict[str, int]
    ) -> None:
        body = {
            "start": "2015-01-01",
            "end": "2015-12-31",
            "indicators": [{"id": "sma", "params": {"n": 200}}],
        }
        out = client.post(f"/api/datasets/{ids['SYNMKT']}/chart", json=body).json()
        assert out["time"][0] >= "2015-01-01"
        assert None not in out["indicators"][0]["outputs"][0]["values"]

    def test_merged_bars_keep_the_extremes(self, client: TestClient, ids: dict[str, int]) -> None:
        full = client.post(f"/api/datasets/{ids['SYNMKT']}/chart", json={}).json()
        short = client.post(f"/api/datasets/{ids['SYNMKT']}/chart", json={"max_bars": 200}).json()
        assert short["merged_bars"] > 1
        assert len(short["time"]) <= 200
        assert max(short["high"]) == max(full["high"])
        assert min(short["low"]) == min(full["low"])
        assert short["close"][-1] == full["close"][-1]
        assert sum(short["volume"]) == pytest.approx(sum(full["volume"]))


class TestStrategies:
    def test_save_rules_and_run_them(self, client: TestClient, ids: dict[str, int]) -> None:
        ref = {
            "kind": "rules",
            "id": "rules",
            "rules": {
                "indicators": [
                    {"id": "fast", "type": "sma", "params": {"n": 20}},
                    {"id": "slow", "type": "sma", "params": {"n": 100}},
                ],
                "entry_long": {
                    "conditions": [{"left": {"ref": "fast"}, "op": "gt", "right": {"ref": "slow"}}]
                },
                "exit_long": {
                    "conditions": [{"left": {"ref": "fast"}, "op": "lt", "right": {"ref": "slow"}}]
                },
            },
        }
        saved = client.post("/api/strategies", json={"name": "Two averages", "definition": ref})
        assert saved.status_code == 201
        assert (
            client.post(
                "/api/strategies", json={"name": "Two averages", "definition": ref}
            ).status_code
            == 422
        )
        config = crossover(ids)
        a = client.post("/api/runs/backtest", json={"config": config}).json()
        b = client.post(
            "/api/runs/backtest",
            json={"config": {**config, "strategy": saved.json()["definition"]}},
        ).json()
        assert a["metrics"] == b["metrics"]
        assert [o["name"] for o in b["result"]["prices"][0]["overlays"]] == ["fast", "slow"]

    def test_audit_catches_a_strategy_that_reads_the_future(
        self, client: TestClient, ids: dict[str, int]
    ) -> None:
        cheat = "def generate(bars, params):\n    return (bars['close'].shift(-1) > bars['close']).astype(float)\n"
        honest = "def generate(bars, params):\n    return (bars['close'] > bars['close'].shift(1)).astype(float)\n"

        def post(code: str) -> dict:
            strategy = {"kind": "python", "id": "p", "code": code}
            return client.post(
                "/api/strategies/audit", json={"dataset": ids["SYNMKT"], "strategy": strategy}
            ).json()

        assert not post(cheat)["passed"]
        assert post(honest)["passed"]

    def test_signal_preview(self, client: TestClient, ids: dict[str, int]) -> None:
        out = client.post(
            "/api/strategies/signals",
            json={
                "dataset": ids["SYNMKT"],
                "strategy": crossover(ids)["strategy"],
                "start": "2015-01-01",
            },
        ).json()
        assert len(out["time"]) == len(out["close"]) == len(out["target"])
        assert {c["target"] for c in out["changes"]} <= {0.0, 1.0}


class TestWorkflow:
    def test_study_report_and_exports(self, client: TestClient, ids: dict[str, int]) -> None:
        config = {
            "title": "Study <script>alert(1)</script>",
            "hypothesis": "A trend rule times this synthetic market better than holding it.",
            "backtest": crossover(ids),
            "grid": {"fast": [10, 20], "slow": [50, 100]},
            "split": "2020-01-01",
            "train_bars": 700,
            "test_bars": 300,
        }
        out = client.post("/api/studies", json=config)
        assert out.status_code == 201, out.text
        study = out.json()
        assert len(study["criteria"]) == 5
        assert study["verdict"] == (
            "supported" if all(c["met"] for c in study["criteria"]) else "not supported"
        )

        item = client.get(f"/api/investigations/{study['investigation_id']}").json()
        assert len(item["experiments"]) == 4
        assert "Decision rule, fixed before running" in item["sections"]["methodology"]
        assert item["sections"]["conclusions"].startswith("The hypothesis is")

        html = client.get(f"/api/reports/{study['report_id']}/html")
        assert "sandbox" in html.headers["content-security-policy"]
        assert "<script>alert(1)" not in html.text  # user text never becomes markup
        for needed in (
            "do not guarantee future results",
            "Synthetic data",
            "Assumptions and limitations",
            "Out-of-sample",
            "SHA-256",
            item["experiments"][0]["result_hash"][:16],
        ):
            assert needed in html.text, needed
        assert "https://" not in html.text.split("<script type=")[0].replace(
            "http://www.w3.org", ""
        )
        assert client.get(f"/api/reports/{study['report_id']}/pdf").content[:5] == b"%PDF-"
        exported = json.loads(client.get(f"/api/reports/{study['report_id']}/json").content)
        assert len(exported["experiments"]) == 4
        book = load_workbook(
            io.BytesIO(client.get(f"/api/reports/{study['report_id']}/xlsx").content)
        )
        assert "Summary" in book.sheetnames
        assert any("trades" in n for n in book.sheetnames)

        first = study["experiment_ids"][0]
        assert client.post(f"/api/experiments/{first}/reproduce").json()["identical"]
        series = client.get(
            f"/api/experiments/{first}/export", params={"fmt": "csv", "table": "series"}
        ).text
        assert series.startswith("time,equity,benchmark")
        assert client.get("/api/experiments/export.csv").text.count("\n") >= 5

    def test_the_server_recomputes_what_it_saves(
        self, client: TestClient, ids: dict[str, int]
    ) -> None:
        body = {
            "kind": "backtest",
            "name": "mine",
            "config": crossover(ids),
            "metrics": {"sharpe": 99},
        }
        assert client.post("/api/experiments", json=body).status_code == 422

    def test_notebook(self, client: TestClient, ids: dict[str, int]) -> None:
        body = {
            "title": "Notebook",
            "dataset_version_ids": [ids["SYNMKT"]],
            "cells": [
                {"code": "r = returns(data['SYNMKT']['close'])\nshow(summary(r), 'Returns')"}
            ],
        }
        made = client.post("/api/investigations", json=body).json()
        run = client.post(f"/api/investigations/{made['id']}/run", json={}).json()
        assert run["last_run"]["ok"], run["last_run"]
        again = client.post(f"/api/investigations/{made['id']}/run", json={}).json()
        assert run["last_run"]["outputs_hash"] == again["last_run"]["outputs_hash"]

    def test_deleting_an_investigation_keeps_its_experiments(
        self, client: TestClient, ids: dict[str, int]
    ) -> None:
        inv = client.post("/api/investigations", json={"title": "Short"}).json()["id"]
        exp = client.post(
            "/api/experiments",
            json={
                "kind": "backtest",
                "name": "kept",
                "config": crossover(ids),
                "investigation_id": inv,
            },
        ).json()["id"]
        assert client.delete(f"/api/investigations/{inv}").status_code == 204
        assert client.get(f"/api/experiments/{exp}").json()["investigation_id"] is None

    def test_portfolio_analysis(self, client: TestClient, ids: dict[str, int]) -> None:
        body = {"datasets": [ids["SYNMKT"], ids["SYNBND"], ids["SYNGLD"]], "bootstrap_samples": 20}
        out = client.post("/api/portfolio/analyse", json=body).json()
        assert sum(out["allocations"]["min_variance"]["weights"]) == pytest.approx(1)

    def test_preferences(self, client: TestClient) -> None:
        client.put("/api/preferences/layout", json={"value": {"a": 1}})
        assert client.get("/api/preferences/layout").json() == {"value": {"a": 1}}


def test_every_report_builder_renders(
    client: TestClient, ids: dict[str, int], tmp_path_factory
) -> None:
    """Each kind of experiment produces a complete report in every format."""
    s = get_services()
    bt = crossover(ids)
    grid = {"fast": [10, 20], "slow": [50, 100]}
    configs = {
        "sweep": {"backtest": bt, "grid": grid},
        "portfolio": {
            "datasets": [ids["SYNMKT"], ids["SYNBND"]],
            "start": "2019-01-01",
            "schedule": "quarterly",
        },
        "risk": {"weights": {str(ids["SYNMKT"]): 0.6, str(ids["SYNBND"]): 0.4}},
        "monte_carlo": {"backtest": bt, "simulation": {"paths": 200, "horizon": 40}},
        "ml": {"dataset": ids["SYNMKT"], "models": ["linear"], "folds": 2},
    }
    saved = [s.experiments.save(k, c, name=f"{k} example")["id"] for k, c in configs.items()]
    report = s.reports.create("All kinds", saved)
    assert set(report["files"]) == {"html", "pdf", "xlsx", "json"}
    text = s.reports.path(report["id"], "html").read_text()
    for k in (
        "Correlation",
        "Range of outcomes",
        "Permutation importance",
        "How fragile",
        "Methods compared",
    ):
        assert k in text
    s.reports.delete(report["id"])
