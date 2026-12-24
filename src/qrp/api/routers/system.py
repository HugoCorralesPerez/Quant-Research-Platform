"""Status, overview, reference catalogues and preferences."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from qrp.analytics.metrics import DEFINITIONS
from qrp.core.provenance import code_version, environment
from qrp.core.types import AssetClass, Frequency, PriceBasis
from qrp.db.models import Preference, SavedStrategy
from qrp.indicators.registry import INDICATORS
from qrp.ml.features import FEATURES
from qrp.montecarlo.engine import DESCRIPTIONS
from qrp.research.sandbox import isolation_level
from qrp.services import Services, get_services

router = APIRouter(tags=["system"])
S = Annotated[Services, Depends(get_services)]


@router.get("/system")
def system(s: S) -> dict[str, Any]:
    store = sum(p.stat().st_size for p in s.settings.store_dir.rglob("*") if p.is_file())
    database = s.settings.data_dir / "db" / "qrp.sqlite"
    return {
        "status": "ok",
        "code": code_version(),
        "environment": environment(),
        "isolation": isolation_level(),
        "network_enabled": s.settings.network_enabled,
        "data_dir": str(s.settings.data_dir),
        "store_bytes": store,
        "database_bytes": database.stat().st_size if database.exists() else 0,
        "max_upload_mb": s.settings.max_upload_mb,
        "sandbox_timeout_s": s.settings.sandbox_timeout_s,
    }


@router.get("/overview")
def overview(s: S) -> dict[str, Any]:
    datasets = s.catalog.list_datasets()
    experiments = s.experiments.search(limit=1000)
    with s.db.session() as db:
        strategies = db.scalar(select(func.count()).select_from(SavedStrategy)) or 0
    return {
        "datasets": {
            "total": len(datasets),
            "bars": sum(d["rows"] for d in datasets),
            "by_origin": Counter(d["origin"] for d in datasets),
            "by_quality": Counter(d["quality"]["status"] for d in datasets),
            "latest": max((d["end"] for d in datasets), default=None),
        },
        "experiments": {
            "total": len(experiments),
            "by_kind": Counter(e["kind"] for e in experiments),
            "recent": experiments[:8],
        },
        "strategies": strategies,
        "investigations": s.investigations.list_all()[:5],
        "reports": s.reports.list_reports()[:5],
    }


@router.get("/reference")
def reference() -> dict[str, Any]:
    """Everything the interface needs to build forms and explain figures."""
    return {
        "metrics": {k: asdict(d) for k, d in DEFINITIONS.items()},
        "indicators": [
            {
                "id": i.id,
                "name": i.name,
                "category": i.category,
                "formula": i.formula,
                "outputs": i.outputs,
                "params": [asdict(p) for p in i.params],
                "overlay": i.overlay,
                "needs_range": i.needs_range,
                "needs_volume": i.needs_volume,
                "note": i.note,
            }
            for i in INDICATORS.values()
        ],
        "features": [
            {
                "id": f.id,
                "description": f.description,
                "needs_volume": f.needs_volume,
                "needs_range": f.needs_range,
            }
            for f in FEATURES.values()
        ],
        "simulation_methods": DESCRIPTIONS,
        "frequencies": [f.value for f in Frequency],
        "asset_classes": [a.value for a in AssetClass],
        "price_bases": [p.value for p in PriceBasis],
    }


class PreferenceBody(BaseModel):
    value: dict[str, Any] = Field(max_length=50)


@router.get("/preferences/{key}")
def get_preference(key: str, s: S) -> dict[str, Any]:
    with s.db.session() as db:
        row = db.get(Preference, key[:64])
        return {"value": row.value if row else {}}


@router.put("/preferences/{key}")
def set_preference(key: str, body: PreferenceBody, s: S) -> dict[str, Any]:
    with s.db.session() as db:
        db.merge(Preference(key=key[:64], value=body.value))
    return {"value": body.value}
