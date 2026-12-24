"""Self-contained interactive HTML report: no network, no external files."""

from __future__ import annotations

import base64
import json
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from qrp.reporting.document import DISCLAIMER, Chart, Document

ASSETS = Path(__file__).parent / "assets"
_FONTS = [
    ("Plex Sans", 400, "ibm-plex-sans-latin-400-normal.woff2"),
    ("Plex Sans", 600, "ibm-plex-sans-latin-600-normal.woff2"),
    ("Plex Condensed", 400, "ibm-plex-sans-condensed-latin-400-normal.woff2"),
    ("Plex Condensed", 500, "ibm-plex-sans-condensed-latin-500-normal.woff2"),
    ("Plex Condensed", 600, "ibm-plex-sans-condensed-latin-600-normal.woff2"),
]


@lru_cache(maxsize=1)
def _fonts() -> str:
    rules = []
    for family, weight, name in _FONTS:
        data = base64.b64encode((ASSETS / name).read_bytes()).decode()
        rules.append(
            f"@font-face{{font-family:'{family}';font-weight:{weight};src:url(data:font/woff2;base64,{data}) format('woff2')}}"
        )
    return "".join(rules)


def _compact(value: Any) -> Any:
    """Six significant digits are more than a chart can show, and halve the file size."""
    if isinstance(value, float):
        return float(f"{value:.7g}")
    if isinstance(value, dict):
        return {k: _compact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_compact(v) for v in value]
    return value


def script_json(data: Any) -> str:
    """JSON that is safe inside a <script> element."""
    text = json.dumps(data, allow_nan=False, separators=(",", ":"), ensure_ascii=False)
    return (
        text.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_html(doc: Document) -> str:
    env = Environment(
        loader=FileSystemLoader(ASSETS),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.tests["block"] = lambda b, name: type(b).__name__ == name
    charts = {
        b.id: _compact(asdict(b)) for s in doc.sections for b in s.blocks if isinstance(b, Chart)
    }
    return env.get_template("report.html.j2").render(
        doc=doc,
        disclaimer=DISCLAIMER,
        fonts=_fonts(),
        charts=script_json(charts),
        echarts=(ASSETS / "echarts.min.js").read_text(encoding="utf-8"),
        script=(ASSETS / "report.js").read_text(encoding="utf-8"),
        style=(ASSETS / "report.css").read_text(encoding="utf-8"),
    )
