"""Investigations: the written side of the research and its reproducible notebook."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update

from qrp.core.errors import ConfigError, NotFoundError
from qrp.core.hashing import config_hash
from qrp.data.catalog import Catalog
from qrp.db.models import Experiment, Investigation, Report
from qrp.db.session import Database
from qrp.research.sandbox import run_notebook

SECTIONS = [
    "objective",
    "hypothesis",
    "methodology",
    "dataset",
    "variables",
    "results",
    "conclusions",
    "limitations",
]
STATUSES = ["draft", "running", "concluded", "rejected"]
MAX_CELLS = 40


class InvestigationService:
    def __init__(self, db: Database, catalog: Catalog) -> None:
        self.db, self.catalog = db, catalog

    @staticmethod
    def _describe(row: Investigation, *, full: bool = True) -> dict[str, Any]:
        out = {
            "id": row.id,
            "title": row.title,
            "status": row.status,
            "dataset_version_ids": row.dataset_version_ids,
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
            "hypothesis": row.sections.get("hypothesis", ""),
        }
        if full:
            out |= {
                "sections": {k: row.sections.get(k, "") for k in SECTIONS},
                "cells": row.cells,
                "last_run": row.last_run,
            }
        return out

    @staticmethod
    def _validate(values: dict[str, Any]) -> dict[str, Any]:
        if "title" in values and not str(values["title"]).strip():
            raise ConfigError("the investigation needs a title")
        if values.get("status") is not None and values["status"] not in STATUSES:
            raise ConfigError(f"the status must be one of {', '.join(STATUSES)}")
        if unknown := set(values.get("sections") or {}) - set(SECTIONS):
            raise ConfigError(f"unknown sections: {', '.join(sorted(unknown))}")
        if len(values.get("cells") or []) > MAX_CELLS:
            raise ConfigError(f"an investigation can hold up to {MAX_CELLS} cells")
        return {k: v for k, v in values.items() if v is not None}

    def create(self, **values: Any) -> dict[str, Any]:
        clean = self._validate({"title": "", **values})
        with self.db.session() as s:
            row = Investigation(
                title=clean["title"].strip()[:200],
                status=clean.get("status", "draft"),
                sections=clean.get("sections", {}),
                dataset_version_ids=clean.get("dataset_version_ids", []),
                cells=clean.get("cells", []),
            )
            s.add(row)
            s.flush()
            return self._describe(row)

    def _get(self, session: Any, investigation_id: int) -> Investigation:
        row = session.get(Investigation, investigation_id)
        if row is None:
            raise NotFoundError(f"investigation {investigation_id} does not exist")
        return row

    def update(self, investigation_id: int, **values: Any) -> dict[str, Any]:
        clean = self._validate(values)
        with self.db.session() as s:
            row = self._get(s, investigation_id)
            if "sections" in clean:
                clean["sections"] = {**row.sections, **clean["sections"]}
            for key, value in clean.items():
                setattr(row, key, value)
            s.flush()
            s.refresh(row)
            return self._describe(row)

    def get(self, investigation_id: int) -> dict[str, Any]:
        with self.db.session() as s:
            return self._describe(self._get(s, investigation_id))

    def list_all(self) -> list[dict[str, Any]]:
        with self.db.session() as s:
            return [
                self._describe(r, full=False)
                for r in s.scalars(select(Investigation).order_by(Investigation.updated_at.desc()))
            ]

    def delete(self, investigation_id: int) -> None:
        """Experiments and reports survive; they only lose the link."""
        with self.db.session() as s:
            row = self._get(s, investigation_id)
            for model in (Experiment, Report):
                s.execute(
                    update(model)
                    .where(model.investigation_id == investigation_id)
                    .values(investigation_id=None)
                )
            s.delete(row)

    def run(self, investigation_id: int, *, seed: int = 0) -> dict[str, Any]:
        """Execute every cell from scratch and record the inputs next to the outputs."""
        item = self.get(investigation_id)
        cells = [str(c.get("code", "")) for c in item["cells"]]
        if not any(c.strip() for c in cells):
            raise ConfigError("add at least one cell with code")
        if not item["dataset_version_ids"]:
            raise ConfigError("select at least one dataset")
        bars = [self.catalog.load(i) for i in item["dataset_version_ids"]]
        output = run_notebook(cells, bars, seed=seed)
        data = [{"symbol": b.symbol, "content_hash": b.meta["content_hash"]} for b in bars]
        last = {
            **output,
            "seed": seed,
            "data": data,
            "run_at": datetime.now(UTC).isoformat(),
            "inputs_hash": config_hash({"cells": cells, "data": data, "seed": seed}),
            "outputs_hash": config_hash(output["cells"]),
        }
        with self.db.session() as s:
            row = self._get(s, investigation_id)
            row.last_run = last
            s.flush()
            s.refresh(row)
            return self._describe(row)


def _iso(value: datetime) -> str:
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()
