"""PDF, Excel, CSV and JSON writers."""

from __future__ import annotations

import csv
import io
import json
import textwrap
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import matplotlib as mpl

mpl.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from qrp.reporting.document import (
    DISCLAIMER,
    Bullets,
    Chart,
    Document,
    Figures,
    Note,
    Table,
    Text,
    num,
    pct,
)

_COLOR = {
    "strategy": "#2f74cf",
    "benchmark": "#7d838a",
    "price": "#2a2d31",
    "accent2": "#c2621f",
    "accent3": "#0b8f79",
    "accent4": "#a67c00",
    "positive": "#0b8f79",
    "negative": "#d2453f",
    "muted": "#a3a8ad",
}
_INK, _INK2 = "#1c1e21", "#6c7278"
CHART_STYLE: Any = {
    "font.family": "DejaVu Sans",
    "font.size": 8,
    "axes.edgecolor": "#b9bec3",
    "axes.linewidth": 0.6,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.axisbelow": True,
    "grid.color": "#e3e5e7",
    "grid.linewidth": 0.5,
    "xtick.color": _INK2,
    "ytick.color": _INK2,
    "axes.labelcolor": _INK2,
    "legend.frameon": False,
    "pdf.fonttype": 42,
}


# -- charts ------------------------------------------------------------------------------------------


def _formatter(unit: str) -> FuncFormatter:
    if unit == "percent":
        return FuncFormatter(lambda v, _: pct(v, 0 if abs(v) >= 0.1 else 1))
    if unit in {"currency", "count"}:
        return FuncFormatter(lambda v, _: num(v, 0))
    return FuncFormatter(lambda v, _: num(v, 2))


def _array(values: Sequence[Any]) -> np.ndarray:
    return np.array([np.nan if v is None else v for v in values], dtype=float)


def draw_chart(chart: Chart, ax: Any) -> None:
    if chart.kind in {"line", "bar"}:
        x: Any = [datetime.fromisoformat(t) for t in chart.x] if chart.time else chart.x
        for s in chart.series:
            y = _array(s.values)
            front = 4 if s.role == "strategy" else 2 if s.role == "muted" else 3
            ax.plot(
                x,
                y,
                color=_COLOR[s.role],
                lw=0.8 if s.role in {"price", "muted"} else 1.3,
                ls="--" if s.dashed else "-",
                label=s.name,
                zorder=front,
            )
            if s.area:
                ax.fill_between(x, y, 0, color=_COLOR[s.role], alpha=0.1, lw=0)
        for kind, marker, role in (("entry", "^", "positive"), ("exit", "v", "negative")):
            points = [m for m in chart.markers if m["kind"] == kind]
            if points:
                ax.scatter(
                    [datetime.fromisoformat(m["x"]) for m in points],
                    [m["y"] for m in points],
                    marker=marker,
                    s=18,
                    color=_COLOR[role],
                    edgecolor="white",
                    lw=0.4,
                    zorder=5,
                    label=kind.capitalize(),
                )
        if chart.time:
            locator = mdates.AutoDateLocator()
            ax.xaxis.set_major_locator(locator)
            ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
        if chart.split:
            ax.axvline(datetime.fromisoformat(chart.split + "T00:00:00+00:00"), color=_INK, lw=0.8)
        for r in chart.reference:
            (ax.axhline if r["axis"] == "y" else ax.axvline)(
                r["value"], color=_INK2, lw=0.8, ls="--"
            )
        if len(chart.series) > 1 or chart.markers:
            ax.legend(loc="upper left", fontsize=7, ncols=3)
        ax.yaxis.set_major_formatter(_formatter(chart.unit))
    elif chart.kind == "histogram":
        edges = np.array(chart.x)
        ax.bar(
            edges[:-1],
            _array(chart.series[0].values),
            width=np.diff(edges) * 0.92,
            align="edge",
            color=_COLOR[chart.series[0].role],
        )
        for r in chart.reference:
            ax.axvline(r["value"], color=_INK, lw=1, ls="--")
            ax.text(r["value"], ax.get_ylim()[1], f" {r['label']}", va="top", fontsize=7)
        ax.xaxis.set_major_formatter(_formatter(chart.unit))
    elif chart.kind == "heatmap":
        cells = np.array([_array(r) for r in chart.cells])
        scale = cells[:, :12] if chart.unit == "percent" and cells.shape[1] == 13 else cells
        low, high = float(np.nanmin(scale)), float(np.nanmax(scale))
        diverging = chart.diverging and low < 0
        top = max(abs(low), abs(high), 1e-12)
        colors = (
            ["#d2453f", "#f0f1f2", "#0b8f79"] if diverging else ["#e8f0fa", "#8db5e6", "#2f74cf"]
        )
        ax.imshow(
            cells,
            cmap=LinearSegmentedColormap.from_list("qrp", colors),
            vmin=-top if diverging else low,
            vmax=top if diverging else high,
            aspect="auto",
            origin="lower" if chart.y_label else "upper",
        )
        ax.set_xticks(range(len(chart.x)), [str(v) for v in chart.x])
        ax.set_yticks(range(len(chart.y)), [str(v) for v in chart.y])
        ax.set(xlabel=chart.x_label, ylabel=chart.y_label)
        ax.grid(visible=False)
        if cells.size <= 500:
            for (j, i), v in np.ndenumerate(cells):
                if np.isfinite(v):
                    ax.text(
                        i,
                        j,
                        num(v * 100, 1) if chart.unit == "percent" else num(v),
                        ha="center",
                        va="center",
                        fontsize=5.5,
                    )
    elif chart.kind == "scatter":
        ax.scatter(
            chart.x,
            _array(chart.series[0].values),
            s=16,
            color=_COLOR["strategy"],
            edgecolor="white",
            lw=0.5,
        )
        ax.set(xlabel=chart.x_label, ylabel=chart.y_label)
    else:
        bands = {s.name: _array(s.values) for s in chart.series}
        ax.fill_between(
            chart.x,
            bands["p5"],
            bands["p95"],
            color=_COLOR["strategy"],
            alpha=0.12,
            lw=0,
            label="5th to 95th percentile",
        )
        ax.fill_between(
            chart.x,
            bands["p25"],
            bands["p75"],
            color=_COLOR["strategy"],
            alpha=0.22,
            lw=0,
            label="25th to 75th percentile",
        )
        ax.plot(chart.x, bands["p50"], color=_COLOR["strategy"], lw=1.3, label="Median")
        ax.set(xlabel=chart.x_label)
        ax.legend(loc="upper left", fontsize=7)
        ax.yaxis.set_major_formatter(_formatter(chart.unit))


# -- PDF ---------------------------------------------------------------------------------------------


class _Pages:
    """Minimal A4 flow layout: blocks are placed from top to bottom and never split a chart."""

    LEFT, RIGHT, TOP, BOTTOM = 0.08, 0.94, 0.94, 0.07

    def __init__(self, pdf: PdfPages, title: str) -> None:
        self.pdf, self.title, self.number = pdf, title, 0
        self.fig: Figure | None = None
        self.y = 0.0

    def new(self) -> Figure:
        self.close()
        self.number += 1
        self.fig = plt.figure(figsize=(8.27, 11.69))
        self.fig.text(self.LEFT, 0.035, DISCLAIMER, fontsize=6.2, color="#8a5a00")
        self.fig.text(self.RIGHT, 0.035, str(self.number), fontsize=7, color=_INK2, ha="right")
        self.y = self.TOP
        return self.fig

    def close(self) -> None:
        if self.fig is not None:
            self.pdf.savefig(self.fig)
            plt.close(self.fig)
            self.fig = None

    def need(self, height: float) -> Figure:
        if self.fig is None or self.y - height < self.BOTTOM:
            return self.new()
        return self.fig

    def text(
        self,
        text: str,
        size: float = 8.5,
        weight: str = "normal",
        color: str = _INK,
        gap: float = 0.008,
        width: int | None = None,
    ) -> None:
        columns = width or int(108 * 8.5 / size)
        lines = [part for raw in text.split("\n") for part in (textwrap.wrap(raw, columns) or [""])]
        step = size * 1.42 / 842
        for line in lines:
            fig = self.need(step)
            fig.text(
                self.LEFT,
                self.y - step,
                line,
                fontsize=size,
                fontweight=weight,
                color=color,
                va="bottom",
            )
            self.y -= step
        self.y -= gap

    def table(self, table: Table) -> None:
        columns = len(table.columns)
        sizes = (
            np.array(
                [
                    min(
                        46,
                        max(len(str(table.columns[i])), *(len(str(r[i])) for r in table.rows), 4),
                    )
                    for i in range(columns)
                ],
                dtype=float,
            )
            if table.rows
            else np.ones(columns)
        )
        widths = sizes / sizes.sum() * (self.RIGHT - self.LEFT)
        size = 6.6
        capacity = [max(4, int(w * 595 / (size * 0.56))) for w in widths]
        step = size * 1.5 / 842

        def draw(row: list[Any], *, bold: bool = False) -> None:
            wrapped = [textwrap.wrap(str(c), capacity[i]) or [""] for i, c in enumerate(row)]
            height = max(len(w) for w in wrapped) * step + 0.0025
            fig = self.need(height)
            x = self.LEFT
            for i, cell in enumerate(wrapped):
                for k, line in enumerate(cell):
                    fig.text(
                        x,
                        self.y - step * (k + 1),
                        line,
                        fontsize=size,
                        va="bottom",
                        color=_INK2 if bold else _INK,
                        fontweight="bold" if bold else "normal",
                    )
                x += widths[i]
            self.y -= height
            fig.add_artist(
                mpl.lines.Line2D(
                    [self.LEFT, self.RIGHT],
                    [self.y, self.y],
                    color="#1c1e21" if bold else "#e3e5e7",
                    lw=0.6 if bold else 0.4,
                )
            )

        self.need(0.09)
        self.text(table.title, 8.5, "bold", gap=0.002)
        draw(table.columns, bold=True)
        for row in table.rows:
            draw(row)
        self.y -= 0.006
        if table.note:
            self.text(table.note, 7, color=_INK2)
        self.y -= 0.01

    def chart(self, chart: Chart) -> None:
        height = min(max(chart.height / 1250, 0.15), 0.55)
        self.need(height + 0.075)
        self.text(chart.title, 8.5, "bold", gap=0.004)
        assert self.fig is not None
        inset = 0.05 if chart.kind != "heatmap" else 0.06
        ax = self.fig.add_axes(
            (self.LEFT + inset, self.y - height, self.RIGHT - self.LEFT - inset, height)
        )
        draw_chart(chart, ax)
        self.y -= height + (0.045 if chart.x_label else 0.03)
        if chart.note:
            self.text(chart.note, 7, color=_INK2)


def render_pdf(doc: Document) -> bytes:
    buffer = io.BytesIO()
    metadata = {"Title": doc.title, "Subject": doc.subtitle, "Creator": "Quant Research Platform"}
    with mpl.rc_context(CHART_STYLE), PdfPages(buffer, metadata=metadata) as pdf:
        page = _Pages(pdf, doc.title)
        page.new()
        page.text(doc.subtitle + ("   (synthetic data)" if doc.synthetic else ""), 9, color=_INK2)
        page.text(doc.title, 20, "bold", gap=0.012)
        page.text(
            f"Quant Research Platform, {doc.created_at[:16].replace('T', ' ')} UTC",
            8,
            color=_INK2,
            gap=0.02,
        )
        for section in doc.sections:
            page.need(0.12)
            page.y -= 0.012
            page.text(section.title, 13, "bold", gap=0.008)
            for block in section.blocks:
                if isinstance(block, Text):
                    page.text(block.text)
                elif isinstance(block, Note):
                    page.text(block.text, color="#8a5a00" if block.tone == "warning" else _INK)
                elif isinstance(block, Bullets):
                    for item in block.items:
                        page.text("•  " + item, 8, gap=0.003)
                    page.y -= 0.008
                elif isinstance(block, Figures):
                    page.table(
                        Table(
                            "Key figures", ["Measure", "Value", ""], [list(i) for i in block.items]
                        )
                    )
                elif isinstance(block, Table):
                    page.table(block)
                else:
                    page.chart(block)
        page.close()
    return buffer.getvalue()


# -- Excel -------------------------------------------------------------------------------------------


def safe_cell(value: Any) -> Any:
    """Stop spreadsheets from evaluating text as a formula, and simplify what they cannot store."""
    if isinstance(value, str):
        return (
            "'" + value
            if value[:1] in {"=", "+", "@", "\t", "\r"}
            or (value[:1] == "-" and len(value) > 1 and not value[1].isdigit())
            else value
        )
    if isinstance(value, dict | list | tuple):
        return json.dumps(value, default=str)
    return value


def _sheet(
    book: Workbook, title: str, columns: list[str], rows: list[list[Any]], *, note: str = ""
) -> None:
    name = "".join(c for c in title if c not in "[]:*?/\\")[:28]
    names = {s.title for s in book.worksheets}
    unique, k = name, 2
    while unique in names:
        unique, k = f"{name[:25]} {k}", k + 1
    ws = book.create_sheet(unique)
    if note:
        ws.append([note])
    ws.append([safe_cell(c) for c in columns])
    head = ws.max_row
    for cell in ws[head]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E9EBED")
    for row in rows:
        ws.append([safe_cell(c) for c in row])
    ws.freeze_panes = ws.cell(head + 1, 1)
    for i in range(1, len(columns) + 1):
        width = max(
            (
                len(str(c.value))
                for c in ws[get_column_letter(i)][head - 1 : head + 60]
                if c.value is not None
            ),
            default=8,
        )
        ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 9), 60)


def main_result(experiment: dict[str, Any]) -> dict[str, Any] | None:
    """The backtest result inside an experiment, if it has one."""
    r = experiment["result"]
    source = {
        "backtest": r,
        "holdout": r.get("out_of_sample"),
        "walk_forward": r.get("result"),
        "ml": r.get("trading"),
    }.get(experiment["kind"])
    return source or None


def series_rows(result: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    s = result["series"]
    names = [k for k in s if k != "time"]
    extra = [(f"{p['symbol']} close", p["close"]) for p in result.get("prices", [])]
    columns = ["time", *names, *[n for n, _ in extra]]
    return columns, [
        list(r) for r in zip(s["time"], *[s[n] for n in names], *[v for _, v in extra], strict=True)
    ]


def trade_rows(result: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    trades = result["trades"]
    columns = list(trades[0]) if trades else ["symbol", "direction", "entry_time", "exit_time"]
    return columns, [[t.get(c) for c in columns] for t in trades]


def metric_rows(result: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    other = result["benchmark_metrics"]
    return ["metric", "strategy", "benchmark", "status", "note"], [
        [k, m["value"], other.get(k, {}).get("value"), m["status"], m["note"]]
        for k, m in result["metrics"].items()
    ]


def render_excel(experiments: list[dict[str, Any]], title: str) -> bytes:
    book = Workbook()
    ws = book.active
    assert ws is not None
    ws.title = "Summary"
    ws.append([safe_cell(title)])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([DISCLAIMER])
    ws.append([])
    columns = [
        "Id",
        "Name",
        "Kind",
        "Created",
        "Hypothesis",
        "Assets",
        "Data hashes",
        "Origin",
        "Config hash",
        "Result hash",
        "Seed",
        "Code",
    ]
    ws.append(columns)
    for cell in ws[4]:
        cell.font = Font(bold=True)
    for e in experiments:
        ws.append(
            [
                safe_cell(v)
                for v in [
                    e["id"],
                    e["name"],
                    e["kind_label"],
                    e["created_at"],
                    e["hypothesis"],
                    " ".join(d["symbol"] for d in e["data"]),
                    " ".join(d["content_hash"][:12] for d in e["data"]),
                    " ".join(sorted({d["origin"] for d in e["data"]})),
                    e["config_hash"],
                    e["result_hash"],
                    e["seed"],
                    f"{e['code_version'].get('package')} {e['code_version'].get('commit') or ''}",
                ]
            ]
        )
    for i in range(1, len(columns) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 22
    for e in experiments:
        tag = f"#{e['id']}"
        _sheet(
            book, f"{tag} config", ["setting", "value"], [[k, v] for k, v in _flatten(e["config"])]
        )
        result = main_result(e)
        if result:
            _sheet(book, f"{tag} metrics", *metric_rows(result))
            _sheet(book, f"{tag} trades", *trade_rows(result))
            _sheet(book, f"{tag} series", *series_rows(result))
        else:
            _sheet(
                book,
                f"{tag} metrics",
                ["metric", "value"],
                [[k, v] for k, v in e["metrics"].items()],
            )
        rows = e["result"].get("rows") or e["result"].get("in_sample", {}).get("rows")
        if isinstance(rows, list):
            keys = [k for k in rows[0] if k != "params"]
            _sheet(
                book,
                f"{tag} sweep",
                [*rows[0]["params"], *keys],
                [[*r["params"].values(), *[r[k] for k in keys]] for r in rows],
            )
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _flatten(value: Any, prefix: str = "") -> list[tuple[str, Any]]:
    if isinstance(value, dict) and value:
        return [
            x for k, v in value.items() for x in _flatten(v, f"{prefix}.{k}" if prefix else str(k))
        ]
    return [(prefix, value)]


# -- CSV and JSON ------------------------------------------------------------------------------------


def to_csv(columns: list[str], rows: list[list[Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([safe_cell(c) for c in columns])
    writer.writerows([[safe_cell(c) for c in r] for r in rows])
    return buffer.getvalue()


def to_json(experiments: list[dict[str, Any]]) -> str:
    return json.dumps(
        {"disclaimer": DISCLAIMER, "experiments": experiments},
        allow_nan=False,
        indent=1,
        default=str,
    )
