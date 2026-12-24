"""Strategy catalogue, saved strategies, signal previews and the look-ahead audit."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from qrp.core.errors import ConfigError, NotFoundError
from qrp.db.models import SavedStrategy
from qrp.services import Services, get_services
from qrp.strategies.library import STRATEGIES
from qrp.strategies.registry import (
    StrategyRef,
    generate_targets,
    strategy_overlays,
    strategy_warmup,
)
from qrp.validation.lookahead import audit

router = APIRouter(prefix="/strategies", tags=["strategies"])
S = Annotated[Services, Depends(get_services)]


@router.get("/library")
def library() -> list[dict[str, Any]]:
    return [
        {
            "id": x.id,
            "name": x.name,
            "description": x.description,
            "hypothesis": x.hypothesis,
            "params": [asdict(p) for p in x.params],
            "category": x.category,
            "rules": x.rules,
            "risks": x.risks,
            "limitations": x.limitations,
        }
        for x in STRATEGIES.values()
    ]


class StrategyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=4000)
    hypothesis: str = Field("", max_length=4000)
    definition: StrategyRef


def _describe(row: SavedStrategy) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "description": row.description,
        "hypothesis": row.hypothesis,
        "definition": row.definition,
        "updated_at": row.updated_at.isoformat(),
    }


@router.get("")
def list_saved(s: S) -> list[dict[str, Any]]:
    with s.db.session() as db:
        return [
            _describe(r) for r in db.scalars(select(SavedStrategy).order_by(SavedStrategy.name))
        ]


def _write(s: Services, body: StrategyBody, strategy_id: int | None) -> dict[str, Any]:
    strategy_warmup(body.definition)  # validates the parameters
    try:
        with s.db.session() as db:
            row = SavedStrategy() if strategy_id is None else db.get(SavedStrategy, strategy_id)
            if row is None:
                raise NotFoundError(f"strategy {strategy_id} does not exist")
            row.name, row.kind = body.name.strip(), body.definition.kind
            row.description, row.hypothesis = body.description, body.hypothesis
            row.definition = body.definition.model_dump(mode="json")
            db.add(row)
            db.flush()
            db.refresh(row)
            return _describe(row)
    except IntegrityError as exc:
        raise ConfigError(f"there is already a strategy called {body.name!r}") from exc


@router.post("", status_code=201)
def create(body: StrategyBody, s: S) -> dict[str, Any]:
    return _write(s, body, None)


@router.put("/{strategy_id}")
def replace(strategy_id: int, body: StrategyBody, s: S) -> dict[str, Any]:
    return _write(s, body, strategy_id)


@router.delete("/{strategy_id}", status_code=204)
def delete(strategy_id: int, s: S) -> None:
    with s.db.session() as db:
        row = db.get(SavedStrategy, strategy_id)
        if row is None:
            raise NotFoundError(f"strategy {strategy_id} does not exist")
        db.delete(row)


class SignalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: int
    strategy: StrategyRef
    start: str | None = None
    end: str | None = None


@router.post("/signals")
def signals(body: SignalRequest, s: S) -> dict[str, Any]:
    """Targets over the price, before any cost or execution assumption."""
    bars = s.catalog.load(body.dataset)
    bars = bars.slice(None, body.end)
    targets = generate_targets(body.strategy, bars)
    lines = strategy_overlays(body.strategy, bars)
    index = bars.slice(body.start, body.end).index
    held = targets.ffill().fillna(0.0)
    moved = (held != held.shift(1).fillna(0.0)).reindex(index).to_numpy(dtype=bool)
    window = held.reindex(index)
    return {
        "symbol": bars.symbol,
        "currency": bars.currency,
        "origin": bars.origin.value,
        "warmup": strategy_warmup(body.strategy),
        "time": [t.isoformat() for t in index],
        "close": bars.close.reindex(index).tolist(),
        "target": window.tolist(),
        "overlays": [
            {
                "name": k,
                "values": [None if not np.isfinite(v) else float(v) for v in x.reindex(index)],
            }
            for k, x in lines.items()
        ],
        "changes": [
            {"time": t.isoformat(), "target": float(v)}
            for t, v, m in zip(index, window, moved, strict=True)
            if m
        ],
        "exposure": float((window.abs() > 0).mean()) if len(window) else 0.0,
    }


class AuditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: int
    strategy: StrategyRef


@router.post("/audit")
def audit_strategy(body: AuditRequest, s: S) -> dict[str, Any]:
    """Recompute the signals with the future removed and with the future altered."""
    return audit(body.strategy, s.catalog.load(body.dataset)).as_dict()
