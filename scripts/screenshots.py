"""Take the pictures in docs/assets/screenshots from the running application.

    uv run python scripts/screenshots.py

It starts a server on an empty data folder, records the demo study and one experiment of each other
kind on the bundled real data, and photographs the pages with headless Chrome. Set CHROME to the
browser's path if it is not in the usual place.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from qrp.config import Settings
from qrp.research.study import run_study
from qrp.services import Services

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets" / "screenshots"
PORT = 8017
URL = f"http://127.0.0.1:{PORT}"
CHROME = os.environ.get("CHROME") or next(
    (
        c
        for c in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            shutil.which("google-chrome"),
            shutil.which("chromium"),
        )
        if c and Path(c).exists()
    ),
    "",
)
CURRENCIES = ("USDEUR", "GBPEUR", "JPYEUR", "CHFEUR", "CADEUR", "AUDEUR", "SEKEUR", "NOKEUR")
METHODS = ["equal_weight", "min_variance", "risk_parity", "max_sharpe"]


def prepare(s: Services) -> dict[str, str]:
    """Fill the empty installation and return the page of every picture."""
    s.seed()
    study = s.study_from_file()
    run_study(s.catalog, s.experiments, s.investigations, s.reports, study)
    ids = [s.catalog.find(c) for c in CURRENCIES]
    eurusd = s.catalog.find("EURUSD")
    backtest = study.backtest.model_dump(mode="json")
    configs: dict[str, tuple[str, str, dict[str, Any]]] = {
        "portfolio": (
            "portfolio",
            "Eight currencies held by a euro investor",
            {"datasets": ids, "methods": METHODS, "lookback": 512, "schedule": "monthly"},
        ),
        "risk": (
            "risk",
            "Equal weights in four currencies",
            {
                "weights": dict.fromkeys(ids[:4], 0.25),
                "shocks": dict.fromkeys(ids[:4], -0.1),
                "limits": {"max_position": 0.3, "target_volatility": 0.06, "max_drawdown": 0.15},
            },
        ),
        "monte-carlo": (
            "monte_carlo",
            "One year of the EUR/USD crossover",
            {"backtest": backtest, "simulation": {"horizon": 256, "paths": 5000}},
        ),
        "machine-learning": (
            "ml",
            "Direction of EUR/USD over five days",
            {"dataset": eurusd, "task": "classification", "horizon": 5},
        ),
    }
    pages = {
        "overview": "/",
        "market-data": f"/market/{eurusd}",
        "research": "/research",
        "strategy-lab": "/strategies",
        "backtest": "/experiments/1",
        "out-of-sample": "/experiments/2",
        "walk-forward": "/experiments/3",
        "robustness": "/experiments/4",
        "experiments": "/experiments",
    }
    for name, (kind, title, config) in configs.items():
        item = s.experiments.save(kind, config, name=title, tags=["gallery"])
        pages[name] = f"/experiments/{item['id']}"
    return pages


def wait_until_ready() -> None:
    for _ in range(100):
        try:
            with urllib.request.urlopen(f"{URL}/api/system", timeout=2) as r:
                json.load(r)
                return
        except OSError:
            time.sleep(0.1)
    raise SystemExit("the server did not start")


def photograph(name: str, page: str) -> str:
    with tempfile.TemporaryDirectory(prefix="qrp-chrome-") as profile:
        subprocess.run(
            [
                CHROME,
                "--headless=new",
                "--hide-scrollbars",
                "--no-first-run",
                "--disable-extensions",
                f"--user-data-dir={profile}",
                "--window-size=1440,1000",
                "--force-device-scale-factor=1.5",
                "--virtual-time-budget=9000",
                f"--screenshot={OUT / f'{name}.png'}",
                URL + page,
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
    return name


@contextmanager
def running_application() -> Iterator[dict[str, str]]:
    """Serve an empty installation with the demo loaded. Yields the page of every picture."""
    if not CHROME:
        raise SystemExit("Chrome was not found; set CHROME to its path")
    with tempfile.TemporaryDirectory(prefix="qrp-shots-") as tmp:
        pages = prepare(Services(Settings(data_dir=Path(tmp))))
        env = {**os.environ, "QRP_DATA_DIR": tmp, "QRP_PORT": str(PORT)}
        server = subprocess.Popen(
            [sys.executable, "-m", "qrp.cli", "serve"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            wait_until_ready()
            yield pages
        finally:
            server.terminate()
            server.wait(timeout=10)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with running_application() as pages, ThreadPoolExecutor(3) as pool:
        for name in pool.map(photograph, pages, pages.values()):
            print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
