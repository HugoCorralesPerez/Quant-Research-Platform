"""Create, list and delete report files."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from qrp.core.errors import ConfigError, NotFoundError
from qrp.data.catalog import Catalog
from qrp.db.models import Investigation, Report
from qrp.db.session import Database
from qrp.experiments.tracking import ExperimentStore
from qrp.reporting.builders import build_document
from qrp.reporting.files import render_excel, render_pdf, to_json
from qrp.reporting.html import render_html

FORMATS = {
    "html": "text/html",
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "json": "application/json",
}


class ReportService:
    def __init__(self, db: Database, catalog: Catalog, store: ExperimentStore) -> None:
        self.db, self.catalog, self.store = db, catalog, store

    def create(
        self,
        title: str,
        experiment_ids: list[int],
        *,
        investigation_id: int | None = None,
        formats: list[str] | None = None,
    ) -> dict[str, Any]:
        wanted = formats or list(FORMATS)
        if unknown := set(wanted) - set(FORMATS):
            raise ConfigError(f"unknown formats: {', '.join(sorted(unknown))}")
        if not title.strip():
            raise ConfigError("the report needs a title")
        if not experiment_ids or len(experiment_ids) > 12:
            raise ConfigError("choose between one and twelve experiments")
        experiments = [self.store.get(i) for i in dict.fromkeys(experiment_ids)]
        datasets: dict[int, dict[str, Any]] = {}
        for e in experiments:
            for d in e["data"]:
                try:
                    datasets[d["version_id"]] = self.catalog.describe(d["version_id"])
                except NotFoundError:  # deleted since; the experiment keeps its own record
                    continue
        investigation = None
        if investigation_id is not None:
            with self.db.session() as s:
                row = s.get(Investigation, investigation_id)
                if row is None:
                    raise NotFoundError(f"investigation {investigation_id} does not exist")
                investigation = {"title": row.title, "sections": dict(row.sections)}
        now = datetime.now(UTC)
        doc = build_document(title.strip(), now.isoformat(), experiments, datasets, investigation)
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48] or "report"
        stem = f"{now:%Y%m%d-%H%M%S-%f}-{slug}"
        files = {}
        for fmt in wanted:
            path = self.db.settings.reports_dir / f"{stem}.{fmt}"
            if fmt == "html":
                path.write_text(render_html(doc), encoding="utf-8")
            elif fmt == "pdf":
                path.write_bytes(render_pdf(doc))
            elif fmt == "xlsx":
                path.write_bytes(render_excel(experiments, title))
            else:
                path.write_text(to_json(experiments), encoding="utf-8")
            files[fmt] = path.name
        with self.db.session() as s:
            report = Report(
                title=title.strip()[:200],
                investigation_id=investigation_id,
                experiment_ids=[e["id"] for e in experiments],
                files=files,
                summary=doc.subtitle,
                created_at=now,
            )
            s.add(report)
            s.flush()
            return self._describe(report)

    def _describe(self, r: Report) -> dict[str, Any]:
        sizes = {
            f: p.stat().st_size
            for f, name in r.files.items()
            if (p := self.db.settings.reports_dir / name).exists()
        }
        created = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=UTC)
        return {
            "id": r.id,
            "title": r.title,
            "summary": r.summary,
            "investigation_id": r.investigation_id,
            "experiment_ids": r.experiment_ids,
            "files": sizes,
            "created_at": created.isoformat(),
        }

    def list_reports(self) -> list[dict[str, Any]]:
        with self.db.session() as s:
            return [self._describe(r) for r in s.scalars(select(Report).order_by(Report.id.desc()))]

    def path(self, report_id: int, fmt: str) -> Path:
        with self.db.session() as s:
            row = s.get(Report, report_id)
            if row is None or fmt not in row.files:
                raise NotFoundError(f"report {report_id} has no {fmt} file")
            path = self.db.settings.reports_dir / Path(row.files[fmt]).name
        if not path.exists():
            raise NotFoundError("the report file is missing from disk")
        return path

    def delete(self, report_id: int) -> None:
        with self.db.session() as s:
            row = s.get(Report, report_id)
            if row is None:
                raise NotFoundError(f"report {report_id} does not exist")
            for name in row.files.values():
                (self.db.settings.reports_dir / Path(name).name).unlink(missing_ok=True)
            s.delete(row)
