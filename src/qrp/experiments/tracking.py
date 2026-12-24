"""Store, search, compare and repeat experiments."""

from __future__ import annotations

import csv
import io
from datetime import UTC
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import defer

from qrp.core.errors import ConfigError, NotFoundError
from qrp.core.hashing import config_hash
from qrp.core.provenance import code_version, environment
from qrp.data.catalog import Catalog
from qrp.db.models import Experiment
from qrp.db.session import Database
from qrp.experiments.runs import RUNS, canonical
from qrp.strategies.registry import effective_params


class ExperimentStore:
    def __init__(self, db: Database, catalog: Catalog) -> None:
        self.db, self.catalog = db, catalog

    # -- running ---------------------------------------------------------------------------------

    def run(
        self, kind: str, config: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Validate and execute. Returns the full configuration, the result and headline metrics."""
        spec = RUNS.get(kind)
        if spec is None:
            raise ConfigError(f"unknown kind of run {kind!r}")
        parsed = spec.config.model_validate(config)
        payload, metrics = spec.execute(self.catalog, parsed)
        return parsed.model_dump(mode="json"), canonical(payload), canonical(metrics)

    def save(
        self,
        kind: str,
        config: dict[str, Any],
        *,
        name: str,
        hypothesis: str = "",
        notes: str = "",
        tags: list[str] | None = None,
        investigation_id: int | None = None,
    ) -> dict[str, Any]:
        """Run and record. The stored result always comes from the engine, never from the caller."""
        if not name.strip():
            raise ConfigError("the experiment needs a name")
        full, payload, metrics = self.run(kind, config)
        spec = RUNS[kind]
        parsed = spec.config.model_validate(full)
        data = []
        for version_id in spec.datasets(parsed):
            d = self.catalog.describe(version_id)
            data.append(
                {
                    k: d[k]
                    for k in (
                        "version_id",
                        "symbol",
                        "source",
                        "content_hash",
                        "frequency",
                        "currency",
                        "origin",
                        "price_basis",
                        "start",
                        "end",
                        "rows",
                    )
                }
            )
        with self.db.session() as s:
            row = Experiment(
                name=name.strip()[:200],
                kind=kind,
                hypothesis=hypothesis,
                notes=notes,
                investigation_id=investigation_id,
                config=full,
                config_hash=config_hash(full),
                data=data,
                metrics=metrics,
                result=payload,
                result_hash=config_hash(payload),
                seed=spec.seed(parsed),
                code_version=code_version(),
                environment=environment(),
                tags=_clean_tags(tags),
            )
            s.add(row)
            s.flush()
            return self._describe(row, full=True)

    def reproduce(self, experiment_id: int) -> dict[str, Any]:
        """Run the stored configuration again and compare it with the stored result."""
        with self.db.session() as s:
            row = self._get(s, experiment_id)
            kind, config, expected = row.kind, dict(row.config), row.result_hash
            stored_metrics, stored_code = dict(row.metrics), dict(row.code_version)
            stored_env = dict(row.environment)
        _, payload, metrics = self.run(kind, config)
        actual = config_hash(payload)
        differences = []
        for key in sorted(set(stored_metrics) | set(metrics)):
            a, b = stored_metrics.get(key), metrics.get(key)
            if a != b:
                differences.append({"metric": key, "stored": a, "now": b})
        now = code_version()
        return {
            "identical": actual == expected,
            "stored_hash": expected,
            "new_hash": actual,
            "differences": differences,
            "same_commit": stored_code.get("commit") == now.get("commit")
            and not now.get("dirty")
            and not stored_code.get("dirty"),
            "stored_code": stored_code,
            "current_code": now,
            "environment_changes": {
                k: [stored_env.get(k), v]
                for k, v in environment().items()
                if stored_env.get(k) != v
            },
        }

    # -- reading ---------------------------------------------------------------------------------

    @staticmethod
    def _get(session: Any, experiment_id: int) -> Experiment:
        row = session.get(Experiment, experiment_id)
        if row is None:
            raise NotFoundError(f"experiment {experiment_id} does not exist")
        return row

    @staticmethod
    def _describe(row: Experiment, *, full: bool = False) -> dict[str, Any]:
        created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC)
        out = {
            "id": row.id,
            "name": row.name,
            "kind": row.kind,
            "kind_label": RUNS[row.kind].label,
            "hypothesis": row.hypothesis,
            "notes": row.notes,
            "tags": row.tags,
            "metrics": row.metrics,
            "data": row.data,
            "config_hash": row.config_hash,
            "result_hash": row.result_hash,
            "seed": row.seed,
            "code_version": row.code_version,
            "environment": row.environment,
            "created_at": created.isoformat(),
            "investigation_id": row.investigation_id,
            "summary": summarise(row.kind, row.config),
        }
        if full:
            out |= {"config": row.config, "result": row.result}
        return out

    def search(
        self,
        *,
        kind: str | None = None,
        tag: str | None = None,
        search: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        with self.db.session() as s:
            query = (
                select(Experiment).options(defer(Experiment.result)).order_by(Experiment.id.desc())
            )
            if kind:
                query = query.where(Experiment.kind == kind)
            if search:
                query = query.where(Experiment.name.icontains(search, autoescape=True))
            rows = [self._describe(r) for r in s.scalars(query.limit(limit))]
        return [r for r in rows if tag is None or tag in r["tags"]]

    def get(self, experiment_id: int) -> dict[str, Any]:
        with self.db.session() as s:
            return self._describe(self._get(s, experiment_id), full=True)

    def update(
        self,
        experiment_id: int,
        *,
        name: str | None = None,
        notes: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Descriptive fields only. Configuration and results are immutable."""
        with self.db.session() as s:
            row = self._get(s, experiment_id)
            if name:
                row.name = name.strip()[:200]
            if notes is not None:
                row.notes = notes
            if tags is not None:
                row.tags = _clean_tags(tags)
            s.flush()
            return self._describe(row)

    def delete(self, experiment_id: int) -> None:
        with self.db.session() as s:
            s.delete(self._get(s, experiment_id))

    # -- comparison ------------------------------------------------------------------------------

    def compare(self, ids: list[int]) -> dict[str, Any]:
        if not 2 <= len(set(ids)) <= 8:
            raise ConfigError("choose between two and eight different experiments")
        items = [self.get(i) for i in dict.fromkeys(ids)]
        issues = comparability(items)
        keys = list(dict.fromkeys(k for i in items for k in i["metrics"]))
        curves = {}
        for i in items:
            series = _equity_series(i)
            if series:
                curves[str(i["id"])] = series
        return {
            "experiments": [
                {
                    k: i[k]
                    for k in ("id", "name", "kind", "kind_label", "created_at", "summary", "tags")
                }
                for i in items
            ],
            "metrics": {k: [i["metrics"].get(k) for i in items] for k in keys},
            "comparable": not any(x["severity"] == "blocking" for x in issues),
            "issues": issues,
            "equity": curves,
        }

    def export_csv(self) -> str:
        rows = self.search(limit=10_000)
        keys = sorted({k for r in rows for k in r["metrics"]})
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "id",
                "name",
                "kind",
                "created_at",
                "symbols",
                "start",
                "end",
                "config_hash",
                "result_hash",
                "seed",
                "commit",
                "tags",
                *keys,
            ]
        )
        for r in rows:
            summary = r["summary"]
            writer.writerow(
                [
                    r["id"],
                    _safe_cell(r["name"]),
                    r["kind"],
                    r["created_at"],
                    " ".join(d["symbol"] for d in r["data"]),
                    summary.get("start"),
                    summary.get("end"),
                    r["config_hash"],
                    r["result_hash"],
                    r["seed"],
                    r["code_version"].get("commit"),
                    _safe_cell(" ".join(r["tags"])),
                    *[r["metrics"].get(k) for k in keys],
                ]
            )
        return buffer.getvalue()


def _safe_cell(text: str) -> str:
    """Stop spreadsheets from evaluating user text as a formula."""
    return "'" + text if text[:1] in {"=", "+", "-", "@", "\t"} else text


def _clean_tags(tags: list[str] | None) -> list[str]:
    return sorted({t.strip().lower()[:32] for t in tags or [] if t.strip()})


def _equity_series(item: dict[str, Any]) -> dict[str, Any] | None:
    result = item["result"]
    source = {
        "backtest": result,
        "holdout": result.get("out_of_sample"),
        "walk_forward": result.get("result"),
    }.get(item["kind"])
    if not source:
        return None
    equity = source["series"]["equity"]
    return {
        "time": source["series"]["time"],
        "value": [None if v is None else v / equity[0] for v in equity],
    }


def summarise(kind: str, config: dict[str, Any]) -> dict[str, Any]:
    """The settings a reader needs to tell experiments apart."""
    parsed = RUNS[kind].config.model_validate(config)
    bt = RUNS[kind].backtest(parsed)
    if bt is None:
        return {"start": config.get("start"), "end": config.get("end")}
    return {
        "strategy": bt.strategy.label if kind != "portfolio" else "Optimised portfolio",
        "params": effective_params(bt.strategy),
        "start": bt.start,
        "end": bt.end,
        "execution": bt.execution.value,
        "commission_bps": bt.costs.commission_bps,
        "slippage_bps": bt.costs.slippage_bps,
        "initial_capital": bt.initial_capital,
    }


# -- comparability -----------------------------------------------------------------------------------


def _effective_period(item: dict[str, Any]) -> tuple[str, str]:
    result = item["result"]
    source = result.get("out_of_sample") or result.get("result") or result
    start, end = source.get("start"), source.get("end")
    if not start and source.get("time"):
        start, end = source["time"][0], source["time"][-1]
    return str(start)[:10], str(end)[:10]


def comparability(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Differences that make a ranking misleading.

    ``blocking`` differences invalidate the comparison: other data, dates, frequency or costs.
    ``caution`` differences may explain part of the gap.
    """
    issues: list[dict[str, Any]] = []

    def check(field: str, severity: str, values: list[Any], message: str) -> None:
        if len({repr(v) for v in values}) > 1:
            issues.append(
                {
                    "field": field,
                    "severity": severity,
                    "message": message,
                    "values": [_text(v) for v in values],
                }
            )

    backtests = [
        RUNS[i["kind"]].backtest(RUNS[i["kind"]].config.model_validate(i["config"])) for i in items
    ]
    check("kind", "blocking", [i["kind"] for i in items], "They are different kinds of analysis.")
    check(
        "assets",
        "blocking",
        [sorted(d["symbol"] for d in i["data"]) for i in items],
        "They use different assets.",
    )
    if not any(x["field"] == "assets" for x in issues):
        check(
            "data",
            "blocking",
            [sorted(d["content_hash"][:12] for d in i["data"]) for i in items],
            "They use different versions of the data.",
        )
    check(
        "origin",
        "blocking",
        [sorted({d["origin"] for d in i["data"]}) for i in items],
        "Real and synthetic data are being compared.",
    )
    check(
        "period",
        "blocking",
        [" to ".join(_effective_period(i)) for i in items],
        "They cover different dates.",
    )
    if all(b is not None for b in backtests):
        bts = [b for b in backtests if b is not None]
        frequency = [
            b.frequency.value if b.frequency else i["data"][0]["frequency"]
            for b, i in zip(bts, items, strict=True)
        ]
        check("frequency", "blocking", frequency, "They use different bar frequencies.")
        check(
            "costs",
            "blocking",
            [b.costs.model_dump() for b in bts],
            "They assume different trading costs.",
        )
        check(
            "execution",
            "blocking",
            [b.execution.value for b in bts],
            "Orders are filled at different moments.",
        )
        check(
            "price_basis",
            "blocking",
            [b.use_adjusted for b in bts],
            "One uses adjusted prices and the other does not.",
        )
        check(
            "risk_free_rate",
            "caution",
            [b.risk_free_rate for b in bts],
            "Ratios use different risk-free rates.",
        )
        check(
            "initial_capital",
            "caution",
            [b.initial_capital for b in bts],
            "Capital differs, which matters with fixed costs or whole units.",
        )
        check(
            "leverage",
            "caution",
            [b.sizing.max_leverage for b in bts],
            "They allow different leverage.",
        )
        check(
            "benchmark",
            "caution",
            [b.benchmark for b in bts],
            "Relative metrics use different benchmarks.",
        )
        check(
            "quality_override",
            "caution",
            [b.allow_failed_quality for b in bts],
            "One of them ignored a failed quality check.",
        )
    versions = [
        (
            i["code_version"].get("package"),
            i["code_version"].get("commit"),
            i["code_version"].get("dirty"),
        )
        for i in items
    ]
    check("code", "caution", versions, "They were run with different versions of the code.")
    return issues


def _text(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k}={v:g}" for k, v in value.items() if v) or "none"
    if isinstance(value, list):
        return ", ".join(map(str, value))
    if isinstance(value, tuple):
        package, commit, dirty = value
        return f"{package} @ {(commit or 'no commit')[:7]}{' (modified)' if dirty else ''}"
    return str(value)
