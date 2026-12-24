"""The documentation must not drift away from the code."""

from __future__ import annotations

import json
import re

import pytest

from qrp.analytics.metrics import DEFINITIONS
from qrp.config import REPO_ROOT, Settings
from qrp.reporting.document import num, p_value, pct

PAGES = sorted(
    [
        *REPO_ROOT.glob("*.md"),
        *(REPO_ROOT / "docs").rglob("*.md"),
        *(REPO_ROOT / "examples").glob("*.md"),
    ]
)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_links_and_images_exist(page) -> None:
    for target in re.findall(r"\]\(([^)\s]+)\)", page.read_text(encoding="utf-8")):
        if not target.startswith(("http", "#")):
            assert (page.parent / target.split("#")[0]).exists(), target


def test_every_metric_is_documented_with_its_formula() -> None:
    text = (REPO_ROOT / "docs" / "PERFORMANCE_METRICS.md").read_text(encoding="utf-8")
    text = text.replace("\\|", "|")
    for d in DEFINITIONS.values():
        assert f"| {d.label} | `{d.formula}` | {d.note} |" in text


def test_documented_settings_exist() -> None:
    for name in ("README.md", ".env.example"):
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        for variable in re.findall(r"QRP_([A-Z_]+)", text):
            assert variable.lower() in Settings.model_fields


def test_published_figures_match_the_record() -> None:
    record = json.loads((REPO_ROOT / "examples/eurusd_study/record.json").read_text())
    for name in ("README.md", "docs/DEMO.md"):
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        assert record["verdict"] in text
        for c in record["criteria"]:
            figures = re.findall(r"−?\d\.\d{2,4}", c["detail"])
            assert any(f[:-1] in text or f in text for f in figures), c
    shipped = json.loads((REPO_ROOT / "examples/eurusd_study/study.json").read_text())
    assert shipped == json.loads((REPO_ROOT / "examples/ma_crossover_eurusd.json").read_text())


def test_number_formats_of_the_reports() -> None:
    assert (num(-0.0), num(-0.001), num(-1234.5), num(None)) == ("0.00", "0.00", "−1,234.50", "—")
    assert (pct(-0.00001), pct(-0.1), pct(0.05, sign=True)) == ("0.00 %", "−10.00 %", "+5.00 %")
    assert (p_value(0.0), p_value(0.0123)) == ("< 0.001", "0.012")
