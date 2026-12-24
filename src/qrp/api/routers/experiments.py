"""Runs, experiment records, comparison and exports."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from qrp.core.errors import ConfigError
from qrp.experiments.runs import RUNS, canonical
from qrp.portfolio.analysis import PortfolioConfig, analyse
from qrp.reporting.files import (
    main_result,
    metric_rows,
    render_excel,
    series_rows,
    to_csv,
    to_json,
    trade_rows,
)
from qrp.services import Services, get_services

router = APIRouter(tags=["experiments"])
S = Annotated[Services, Depends(get_services)]


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any]


@router.get("/runs")
def kinds() -> list[dict[str, str]]:
    return [{"id": k.id, "label": k.label} for k in RUNS.values()]


@router.post("/runs/{kind}")
def run(kind: str, body: RunBody, s: S) -> dict[str, Any]:
    """Execute without recording anything."""
    config, result, metrics = s.experiments.run(kind, body.config)
    return {"kind": kind, "config": config, "result": result, "metrics": metrics}


@router.post("/portfolio/analyse")
def analyse_portfolio(body: PortfolioConfig, s: S) -> dict[str, Any]:
    out: dict[str, Any] = canonical(analyse(s.catalog, body))
    return out


class SaveBody(RunBody):
    kind: str
    name: str = Field(min_length=1, max_length=200)
    hypothesis: str = Field("", max_length=8000)
    notes: str = Field("", max_length=8000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    investigation_id: int | None = None


@router.post("/experiments", status_code=201)
def save(body: SaveBody, s: S) -> dict[str, Any]:
    """Run again and record. The server never stores results computed elsewhere."""
    if body.investigation_id is not None:
        s.investigations.get(body.investigation_id)
    return s.experiments.save(
        body.kind,
        body.config,
        name=body.name,
        hypothesis=body.hypothesis,
        notes=body.notes,
        tags=body.tags,
        investigation_id=body.investigation_id,
    )


@router.get("/experiments")
def search(
    s: S,
    kind: str | None = None,
    tag: str | None = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 300,
) -> list[dict[str, Any]]:
    return s.experiments.search(kind=kind, tag=tag, search=q, limit=limit)


@router.get("/experiments/export.csv")
def export_all(s: S) -> Response:
    return _download(s.experiments.export_csv(), "text/csv", "experiments.csv")


@router.get("/experiments/compare")
def compare(s: S, ids: Annotated[list[int], Query()]) -> dict[str, Any]:
    return s.experiments.compare(ids)


@router.get("/experiments/{experiment_id}")
def get(experiment_id: int, s: S) -> dict[str, Any]:
    return s.experiments.get(experiment_id)


class UpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=8000)
    tags: list[str] | None = Field(None, max_length=20)


@router.patch("/experiments/{experiment_id}")
def update(experiment_id: int, body: UpdateBody, s: S) -> dict[str, Any]:
    return s.experiments.update(experiment_id, name=body.name, notes=body.notes, tags=body.tags)


@router.delete("/experiments/{experiment_id}", status_code=204)
def delete(experiment_id: int, s: S) -> None:
    s.experiments.delete(experiment_id)


@router.post("/experiments/{experiment_id}/reproduce")
def reproduce(experiment_id: int, s: S) -> dict[str, Any]:
    return s.experiments.reproduce(experiment_id)


@router.get("/experiments/{experiment_id}/export")
def export_one(
    experiment_id: int,
    s: S,
    fmt: Literal["json", "csv", "xlsx"] = "json",
    table: Literal["metrics", "trades", "series"] = "series",
) -> Response:
    item = s.experiments.get(experiment_id)
    stem = f"experiment-{experiment_id}"
    if fmt == "json":
        return _download(to_json([item]), "application/json", f"{stem}.json")
    if fmt == "xlsx":
        return _download(
            render_excel([item], item["name"]),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f"{stem}.xlsx",
        )
    result = main_result(item)
    if result is None:
        if table != "metrics":
            raise ConfigError(f"this kind of experiment has no {table} table")
        return _download(
            to_csv(["metric", "value"], [[k, v] for k, v in item["metrics"].items()]),
            "text/csv",
            f"{stem}-metrics.csv",
        )
    columns, rows = {"metrics": metric_rows, "trades": trade_rows, "series": series_rows}[table](
        result
    )
    return _download(to_csv(columns, rows), "text/csv", f"{stem}-{table}.csv")


def _download(content: str | bytes, media: str, name: str) -> Response:
    return Response(
        content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )
