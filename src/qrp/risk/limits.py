"""User-defined limits and their alerts. They describe a configuration; they are not advice."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class RiskLimits(BaseModel):
    max_gross_exposure: float | None = Field(1.0, gt=0, le=10)
    max_position: float | None = Field(0.4, gt=0, le=10)
    max_concentration: float | None = Field(
        0.35, gt=0, le=1, description="Herfindahl index of the weights"
    )
    max_period_loss: float | None = Field(0.03, gt=0, le=1, description="One-period VaR 95 %")
    max_drawdown: float | None = Field(0.25, gt=0, le=1)
    target_volatility: float | None = Field(0.12, gt=0, le=5)


_LABELS = {
    "max_gross_exposure": "Gross exposure",
    "max_position": "Largest position",
    "max_concentration": "Concentration (HHI)",
    "max_period_loss": "One-period VaR 95 %",
    "max_drawdown": "Maximum drawdown",
    "target_volatility": "Annual volatility",
}


def evaluate(limits: RiskLimits, measured: dict[str, float]) -> list[dict[str, Any]]:
    """Compare measurements with limits. A warning starts at 80 % of the limit."""
    out = []
    for key, label in _LABELS.items():
        limit = getattr(limits, key)
        if limit is None or key not in measured:
            continue
        value = abs(measured[key])
        usage = value / limit
        status: Literal["ok", "warning", "breach"] = (
            "breach" if usage > 1 + 1e-9 else "warning" if usage >= 0.8 else "ok"
        )
        out.append(
            {
                "id": key,
                "label": label,
                "value": value,
                "limit": limit,
                "usage": usage,
                "status": status,
            }
        )
    return out
