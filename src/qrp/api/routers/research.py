"""Investigations, complete studies and reports."""

from __future__ import annotations

import threading
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from qrp.core.errors import ConfigError
from qrp.reporting.service import FORMATS
from qrp.research.sandbox import isolation_level
from qrp.research.study import StudyConfig, run_study
from qrp.services import Services, get_services

router = APIRouter(tags=["research"])
S = Annotated[Services, Depends(get_services)]
# A report runs its own scripts. The sandbox gives it an opaque origin, away from the API.
REPORT_CSP = "sandbox allow-scripts allow-downloads allow-modals; default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; font-src data:; img-src data: blob:"
_study_lock = threading.Lock()


class Cell(BaseModel):
    code: str = Field("", max_length=50_000)


class InvestigationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, max_length=200)
    status: str | None = None
    sections: dict[str, str] | None = None
    dataset_version_ids: list[int] | None = Field(None, max_length=20)
    cells: list[Cell] | None = None


@router.get("/investigations")
def list_all(s: S) -> list[dict[str, Any]]:
    return s.investigations.list_all()


@router.post("/investigations", status_code=201)
def create(body: InvestigationBody, s: S) -> dict[str, Any]:
    return s.investigations.create(**body.model_dump(exclude_none=True))


@router.get("/investigations/{investigation_id}")
def get(investigation_id: int, s: S) -> dict[str, Any]:
    item = s.investigations.get(investigation_id)
    linked = [
        e for e in s.experiments.search(limit=1000) if e["investigation_id"] == investigation_id
    ]
    return {**item, "experiments": linked, "isolation": isolation_level()}


@router.patch("/investigations/{investigation_id}")
def update(investigation_id: int, body: InvestigationBody, s: S) -> dict[str, Any]:
    return s.investigations.update(investigation_id, **body.model_dump(exclude_none=True))


@router.delete("/investigations/{investigation_id}", status_code=204)
def delete(investigation_id: int, s: S) -> None:
    s.investigations.delete(investigation_id)


class NotebookRun(BaseModel):
    seed: int = 0


@router.post("/investigations/{investigation_id}/run")
def run(investigation_id: int, body: NotebookRun, s: S) -> dict[str, Any]:
    return s.investigations.run(investigation_id, seed=body.seed)


# -- studies -----------------------------------------------------------------------------------------


@router.post("/studies", status_code=201)
def study(body: StudyConfig, s: S) -> dict[str, Any]:
    """Hypothesis, backtest, sensitivity, out-of-sample, walk-forward, stress tests and report."""
    if not _study_lock.acquire(blocking=False):
        raise ConfigError("another study is running; wait for it to finish")
    try:
        return run_study(s.catalog, s.experiments, s.investigations, s.reports, body)
    finally:
        _study_lock.release()


@router.get("/studies/demo")
def demo_config(s: S) -> dict[str, Any]:
    return s.study_from_file().model_dump(mode="json")


# -- reports -----------------------------------------------------------------------------------------


class ReportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    experiment_ids: list[int] = Field(min_length=1, max_length=12)
    investigation_id: int | None = None
    formats: list[str] | None = None


@router.get("/reports")
def list_reports(s: S) -> list[dict[str, Any]]:
    return s.reports.list_reports()


@router.post("/reports", status_code=201)
def create_report(body: ReportBody, s: S) -> dict[str, Any]:
    return s.reports.create(
        body.title,
        body.experiment_ids,
        investigation_id=body.investigation_id,
        formats=body.formats,
    )


@router.get("/reports/{report_id}/{fmt}")
def report_file(report_id: int, fmt: str, s: S) -> Response:
    path = s.reports.path(report_id, fmt)
    headers = {"Content-Security-Policy": REPORT_CSP} if fmt == "html" else None
    return FileResponse(
        path,
        media_type=FORMATS[fmt],
        headers=headers,
        filename=path.name,
        content_disposition_type="inline" if fmt in {"html", "pdf"} else "attachment",
    )


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: int, s: S) -> None:
    s.reports.delete(report_id)
