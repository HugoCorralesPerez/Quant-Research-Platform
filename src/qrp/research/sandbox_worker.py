"""Child process that runs user code. Started by `sandbox.py`; never import it from the platform.

Protocol: argv[1] is a working directory with request.json and one Parquet file per dataset. The
worker writes response.json there. User output to stdout is captured, not used as a channel.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import resource
import sys
import traceback
from pathlib import Path
from typing import Any

MAX_TEXT = 20_000
MAX_ROWS = 200
MAX_POINTS = 4000


def _limit(cpu_seconds: int) -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024, 64 * 1024 * 1024))
    with contextlib.suppress(ValueError, OSError):
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _error(exc: BaseException) -> str:
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename.startswith("<")]
    where = f" (line {frames[-1].lineno})" if frames else ""
    return f"{type(exc).__name__}: {exc}{where}"[:2000]


def main() -> None:
    work = Path(sys.argv[1])
    request = json.loads((work / "request.json").read_text())

    # Heavy imports happen before the limits so that only user code consumes the CPU budget.
    import numpy as np
    import pandas as pd
    import scipy
    import scipy.stats

    from qrp.indicators import core as indicators

    allowed: dict[str, Any] = {
        "numpy": np,
        "pandas": pd,
        "scipy": scipy,
        "scipy.stats": scipy.stats,
    }
    tools: dict[str, Any] = {}
    # statsmodels takes about a second to import, and strategies rarely use it.
    if request["mode"] == "notebook" or "statsmodels" in request.get("code", ""):
        import statsmodels
        import statsmodels.api as sm

        from qrp.research.analysis import TOOLS

        allowed.update({"statsmodels": statsmodels, "statsmodels.api": sm})
        tools = {"sm": sm, **TOOLS}
    for name in ("math", "statistics", "itertools", "functools", "collections", "datetime"):
        allowed[name] = __import__(name)

    def guarded_import(
        name: str, _globals: Any = None, _locals: Any = None, fromlist: Any = (), level: int = 0
    ) -> Any:
        if level or name not in allowed:
            raise ImportError(f"importing {name!r} is not allowed here")
        root = name.split(".")[0]
        return allowed[name] if fromlist else allowed[root]

    import builtins

    names = [
        "abs",
        "all",
        "any",
        "bool",
        "dict",
        "divmod",
        "enumerate",
        "filter",
        "float",
        "frozenset",
        "int",
        "isinstance",
        "issubclass",
        "iter",
        "len",
        "list",
        "map",
        "max",
        "min",
        "next",
        "pow",
        "print",
        "range",
        "repr",
        "reversed",
        "round",
        "set",
        "slice",
        "sorted",
        "str",
        "sum",
        "tuple",
        "zip",
        "Exception",
        "ValueError",
        "TypeError",
        "KeyError",
        "IndexError",
        "ZeroDivisionError",
        "True",
        "False",
        "None",
    ]
    safe = {n: getattr(builtins, n) for n in names if hasattr(builtins, n)}
    safe["__import__"] = guarded_import
    safe["__build_class__"] = builtins.__build_class__

    frames = [pd.read_parquet(work / f"data_{i}.parquet") for i in range(request["datasets"])]
    base: dict[str, Any] = {
        "np": np,
        "pd": pd,
        "indicators": indicators,
        "stats": scipy.stats,
        **tools,
    }
    response: dict[str, Any] = {}
    _limit(request["cpu_seconds"])

    if request["mode"] == "strategy":
        scope = {"__builtins__": safe, "__name__": "strategy", **base}
        try:
            exec(compile(request["code"], "<strategy>", "exec"), scope)  # noqa: S102
            fn = scope.get("generate")
            if not callable(fn):
                raise ValueError("define a function generate(bars, params)")
            for i, frame in enumerate(frames):
                out = fn(frame.copy(), dict(request["params"]))
                if not isinstance(out, pd.Series):
                    out = pd.Series(np.asarray(out, dtype=float), index=frame.index)
                if len(out) != len(frame) or not out.index.equals(frame.index):
                    raise ValueError("generate must return one value per bar, on the same index")
                out.astype(float).to_frame("target").to_parquet(work / f"out_{i}.parquet")
            response["ok"] = True
        except BaseException as exc:
            response = {"ok": False, "error": _error(exc)}
    else:
        scope = {"__builtins__": safe, "__name__": "notebook", **base}
        data = {}
        for meta, frame in zip(request["meta"], frames, strict=True):
            data[meta["symbol"]] = frame
        scope["data"] = data
        scope["ppy"] = {m["symbol"]: m["ppy"] for m in request["meta"]}
        scope["bars"] = frames[0] if frames else None
        np.random.seed(request["seed"])  # noqa: NPY002
        scope["rng"] = np.random.default_rng(request["seed"])
        results: list[dict[str, Any]] = []
        failed = False
        for n, cell in enumerate(request["cells"]):
            if failed:
                results.append({"status": "skipped", "stdout": "", "outputs": []})
                continue
            outputs: list[dict[str, Any]] = []
            buffer = io.StringIO()

            def show(value: Any, title: str = "", _out: list[dict[str, Any]] = outputs) -> None:
                _out.append(_render(value, title, np, pd))

            scope["show"] = show
            scope["chart"] = lambda value, title="", _out=outputs: _out.append(
                _chart(value, title, np, pd)
            )
            try:
                tree = ast.parse(cell, f"<cell {n + 1}>")
                last = (
                    tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
                )
                with contextlib.redirect_stdout(buffer):
                    exec(compile(tree, f"<cell {n + 1}>", "exec"), scope)  # noqa: S102
                    if last is not None:
                        expression = compile(ast.Expression(last.value), f"<cell {n + 1}>", "eval")
                        value = eval(expression, scope)  # noqa: S307
                        if value is not None:
                            outputs.append(_render(value, "", np, pd))
                results.append(
                    {"status": "ok", "stdout": buffer.getvalue()[:MAX_TEXT], "outputs": outputs}
                )
            except BaseException as exc:
                failed = True
                results.append(
                    {
                        "status": "error",
                        "stdout": buffer.getvalue()[:MAX_TEXT],
                        "outputs": outputs,
                        "error": _error(exc),
                    }
                )
        response = {"ok": not failed, "cells": results}
    (work / "response.json").write_text(json.dumps(response, allow_nan=False, default=str))


def _number(x: Any) -> Any:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return str(x)
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return int(f) if isinstance(x, int) else f


def _render(value: Any, title: str, np: Any, pd: Any) -> dict[str, Any]:
    if isinstance(value, pd.Series):
        value = value.to_frame(value.name if value.name is not None else "value")
    if isinstance(value, pd.DataFrame):
        head = value.iloc[:MAX_ROWS]
        return {
            "type": "table",
            "title": title,
            "columns": [str(head.index.name or "")] + [str(c) for c in head.columns],
            "rows": [
                [str(i), *[_number(v) for v in row]]
                for i, row in zip(head.index, head.to_numpy(dtype=object), strict=True)
            ],
            "total_rows": len(value),
        }
    if (
        isinstance(value, dict)
        and value
        and all(not isinstance(v, dict | list | pd.DataFrame | pd.Series) for v in value.values())
    ):
        return {
            "type": "table",
            "title": title,
            "columns": ["", "value"],
            "rows": [[str(k), _number(v)] for k, v in value.items()],
            "total_rows": len(value),
        }
    return {"type": "text", "title": title, "text": repr(value)[:MAX_TEXT]}


def _chart(value: Any, title: str, np: Any, pd: Any) -> dict[str, Any]:
    frame = (
        value.to_frame(value.name or "value")
        if isinstance(value, pd.Series)
        else pd.DataFrame(value)
    )
    step = max(1, int(np.ceil(len(frame) / MAX_POINTS)))
    frame = frame.iloc[::step].iloc[:, :8]
    dates = isinstance(frame.index, pd.DatetimeIndex)
    return {
        "type": "chart",
        "title": title,
        "x": [i.isoformat() if dates else _number(i) for i in frame.index],
        "time": dates,
        "series": [
            {"name": str(c), "values": [_number(v) for v in frame[c]]} for c in frame.columns
        ],
    }


if __name__ == "__main__":
    main()
