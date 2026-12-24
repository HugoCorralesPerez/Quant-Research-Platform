"""Wires the services together. Shared by the API, the command line and the tests."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from qrp.config import REPO_ROOT, Settings
from qrp.data.bundled import seed
from qrp.data.catalog import Catalog
from qrp.db.session import Database
from qrp.experiments.tracking import ExperimentStore
from qrp.reporting.service import ReportService
from qrp.research.investigations import InvestigationService
from qrp.research.study import StudyConfig

DEMO_FILE = REPO_ROOT / "examples" / "ma_crossover_eurusd.json"


class Services:
    def __init__(self, settings: Settings | None = None) -> None:
        self.db = Database(settings)
        self.settings = self.db.settings
        self.catalog = Catalog(self.db)
        self.experiments = ExperimentStore(self.db, self.catalog)
        self.investigations = InvestigationService(self.db, self.catalog)
        self.reports = ReportService(self.db, self.catalog, self.experiments)

    def seed(self) -> int:
        return seed(self.catalog)

    def study_from_file(self, path: Path = DEMO_FILE) -> StudyConfig:
        """Study files name the symbol instead of a dataset id, so that they work on any machine."""
        raw = json.loads(path.read_text(encoding="utf-8"))
        symbol = raw.pop("symbol")
        raw["backtest"]["datasets"] = [self.catalog.find(symbol)]
        return StudyConfig.model_validate(raw)


@lru_cache(maxsize=1)
def get_services() -> Services:
    return Services()
