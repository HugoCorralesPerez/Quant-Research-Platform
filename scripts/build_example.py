"""Rebuild examples/eurusd_study and docs/assets/charts from an empty installation.

    uv run python scripts/build_example.py

Everything is computed by the same functions that the application uses. Nothing is edited by hand.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import matplotlib as mpl
import matplotlib.pyplot as plt

from qrp.config import Settings
from qrp.reporting.builders import build_document
from qrp.reporting.document import Chart
from qrp.reporting.files import CHART_STYLE, draw_chart
from qrp.research.study import run_study
from qrp.services import DEMO_FILE, Services

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "eurusd_study"
CHARTS = ROOT / "docs" / "assets" / "charts"
RECORD = ("id", "name", "kind", "hypothesis", "config", "data", "metrics", "config_hash")
RECORD += ("result_hash", "seed", "code_version", "environment", "created_at")
# Chart id in the report -> file name.
PICTURES = {
    "price-EURUSD": "price-and-signals",
    "equity": "equity",
    "drawdown": "drawdown",
    "monthly": "monthly-returns",
    "is-map": "sensitivity",
    "rank": "before-and-after",
    "random": "random-timing",
}


def draw(charts: list[Chart]) -> list[str]:
    CHARTS.mkdir(parents=True, exist_ok=True)
    done: list[str] = []
    for chart in charts:
        name = next((f for part, f in PICTURES.items() if chart.id.endswith(f"-{part}")), None)
        if name is None or name in done:
            continue
        with mpl.rc_context({**CHART_STYLE, "font.size": 9}):
            fig, ax = plt.subplots(figsize=(9, chart.height / 95), layout="constrained")
            draw_chart(chart, ax)
            if ax.get_legend():
                ax.legend(loc="lower left", bbox_to_anchor=(0, 1), ncols=6, frameon=False)
            ax.set_title(
                chart.title, loc="left", fontsize=11, pad=22 if len(chart.series) > 1 else 8
            )
            fig.savefig(CHARTS / f"{name}.png", dpi=160, metadata={"Software": None})
            plt.close(fig)
        done.append(name)
    return done


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="qrp-example-") as tmp:
        s = Services(Settings(data_dir=Path(tmp)))
        s.seed()
        study = s.study_from_file()
        out = run_study(s.catalog, s.experiments, s.investigations, s.reports, study, print)
        experiments: list[dict[str, Any]] = [s.experiments.get(i) for i in out["experiment_ids"]]
        EXAMPLE.mkdir(parents=True, exist_ok=True)
        for fmt in ("html", "pdf"):
            shutil.copyfile(s.reports.path(out["report_id"], fmt), EXAMPLE / f"report.{fmt}")
        verdict = {k: out[k] for k in ("verdict", "criteria", "results", "conclusion")}
        record = {**verdict, "experiments": [{k: e[k] for k in RECORD} for e in experiments]}
        (EXAMPLE / "record.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        shutil.copyfile(DEMO_FILE, EXAMPLE / "study.json")
        datasets = {i: s.catalog.describe(i) for i in study.backtest.datasets}
        doc = build_document(study.title, experiments[0]["created_at"], experiments, datasets)
        charts = [b for section in doc.sections for b in section.blocks if isinstance(b, Chart)]
        print("Charts:", ", ".join(draw(charts)))
    print(out["conclusion"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
