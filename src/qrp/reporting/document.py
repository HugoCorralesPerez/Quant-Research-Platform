"""Format-independent report model. The HTML, PDF and Excel writers all render the same document."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal[
    "strategy",
    "benchmark",
    "price",
    "accent2",
    "accent3",
    "accent4",
    "positive",
    "negative",
    "muted",
]

DISCLAIMER = (
    "Historical and simulated results do not guarantee future results. "
    "This document describes an experiment; it is not investment advice."
)


@dataclass
class Series:
    name: str
    values: Sequence[float | None]
    role: Role = "strategy"
    dashed: bool = False
    area: bool = False


@dataclass
class Chart:
    """One plot. `x` holds ISO dates when `time` is set, otherwise numbers or category names."""

    id: str
    title: str
    kind: Literal["line", "bar", "histogram", "heatmap", "scatter", "fan"]
    x: list[Any] = field(default_factory=list)
    series: list[Series] = field(default_factory=list)
    unit: Literal["percent", "ratio", "currency", "price", "count"] = "ratio"
    time: bool = False
    note: str = ""
    markers: list[dict[str, Any]] = field(default_factory=list)  # {x, y, kind: entry | exit}
    reference: list[dict[str, Any]] = field(default_factory=list)  # {value, label, axis: x | y}
    split: str | None = None  # start of the out-of-sample period
    y: list[Any] = field(default_factory=list)  # heatmap rows
    cells: list[list[float | None]] = field(default_factory=list)  # heatmap values [row][column]
    diverging: bool = False
    x_label: str = ""
    y_label: str = ""
    height: int = 300


@dataclass
class Table:
    title: str
    columns: list[str]
    rows: list[list[Any]]
    note: str = ""


@dataclass
class Text:
    text: str


@dataclass
class Bullets:
    items: list[str]


@dataclass
class Note:
    text: str
    tone: Literal["info", "warning"] = "info"


@dataclass
class Figures:
    items: list[tuple[str, str, str]]  # label, value, context


Block = Chart | Table | Text | Bullets | Note | Figures


@dataclass
class Section:
    title: str
    blocks: list[Block] = field(default_factory=list)


@dataclass
class Document:
    title: str
    subtitle: str
    created_at: str
    sections: list[Section]
    provenance: list[tuple[str, str]] = field(default_factory=list)
    synthetic: bool = False


# -- number formats ----------------------------------------------------------------------------------


def _minus(text: str) -> str:
    """Real minus sign, and no sign on values that round to zero."""
    return text.replace("-", "" if not text.strip("-0.,% ") else "−")


def pct(value: float | None, digits: int = 2, *, sign: bool = False) -> str:
    if value is None:
        return "—"
    return _minus(f"{value * 100:{'+' if sign else ''},.{digits}f} %")


def num(value: float | None, digits: int = 2) -> str:
    return "—" if value is None else _minus(f"{value:,.{digits}f}")


def p_value(value: float | None) -> str:
    """A p-value is never zero, so small ones are shown as a bound."""
    if value is None:
        return "—"
    return "< 0.001" if value < 0.001 else num(value, 3)


def by_unit(value: float | None, unit: str) -> str:
    if value is None:
        return "—"
    if unit in {"percent", "probability"}:
        return pct(value)
    if unit == "count":
        return num(value, 0)
    if unit == "bars":
        return num(value, 0 if float(value).is_integer() else 1)
    return num(value, 2)
