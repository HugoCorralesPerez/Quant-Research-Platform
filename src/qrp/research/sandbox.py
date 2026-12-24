"""Run user Python in a restricted child process. See ADR 0006 for what this does and does not stop."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from qrp.config import get_settings
from qrp.core.errors import SandboxError
from qrp.core.types import Bars

ALLOWED_IMPORTS = {
    "numpy",
    "pandas",
    "scipy",
    "scipy.stats",
    "statsmodels",
    "statsmodels.api",
    "math",
    "statistics",
    "itertools",
    "functools",
    "collections",
    "datetime",
}
_FORBIDDEN_NAMES = {
    "eval",
    "exec",
    "compile",
    "open",
    "input",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "breakpoint",
    "help",
    "memoryview",
    "type",
    "object",
    "super",
    "dir",
    "classmethod",
}
# Methods of allowed libraries that read or write files, load native code or evaluate strings.
_FORBIDDEN_ATTRIBUTES = {
    "eval",
    "query",
    "read_csv",
    "read_parquet",
    "read_pickle",
    "read_sql",
    "read_html",
    "read_json",
    "read_excel",
    "read_table",
    "read_fwf",
    "read_clipboard",
    "read_feather",
    "read_hdf",
    "read_orc",
    "read_xml",
    "read_stata",
    "read_sas",
    "read_spss",
    "to_csv",
    "to_parquet",
    "to_pickle",
    "to_sql",
    "to_excel",
    "to_json",
    "to_hdf",
    "to_feather",
    "to_clipboard",
    "to_stata",
    "to_html",
    "to_latex",
    "to_orc",
    "to_xml",
    "to_markdown",
    "load",
    "save",
    "savez",
    "savez_compressed",
    "loadtxt",
    "savetxt",
    "genfromtxt",
    "fromfile",
    "tofile",
    "memmap",
    "DataSource",
    "ctypeslib",
    "f2py",
    "distutils",
    "testing",
    "io",
    "lib",
    "core",
    "compat",
    "ExcelFile",
    "ExcelWriter",
    "HDFStore",
    "sys",
    "os",
    "subprocess",
    "datasets",
    "format_map",
    "gi_frame",
    "cr_frame",
    "tb_frame",
    "f_globals",
    "f_builtins",
    "f_locals",
    "f_back",
}


def check_code(code: str) -> None:
    """Static allow-list. Raises SandboxError with the offending line."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise SandboxError(f"syntax error on line {exc.lineno}: {exc.msg}") from exc
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in ALLOWED_IMPORTS:
                    raise SandboxError(f"line {line}: importing {alias.name!r} is not allowed")
        elif isinstance(node, ast.ImportFrom):
            if node.level or node.module not in ALLOWED_IMPORTS:
                raise SandboxError(f"line {line}: importing from {node.module!r} is not allowed")
            for alias in node.names:
                if alias.name in _FORBIDDEN_ATTRIBUTES or alias.name.startswith("_"):
                    raise SandboxError(f"line {line}: importing {alias.name!r} is not allowed")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in _FORBIDDEN_ATTRIBUTES:
                raise SandboxError(f"line {line}: the attribute {node.attr!r} is not allowed")
        elif isinstance(node, ast.Name):
            if node.id in _FORBIDDEN_NAMES or node.id.startswith("__"):
                raise SandboxError(f"line {line}: {node.id!r} is not allowed")
        elif isinstance(node, ast.Global | ast.Nonlocal | ast.AsyncFunctionDef | ast.Await):
            raise SandboxError(f"line {line}: this statement is not allowed")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "__" in node.value:
            raise SandboxError(f"line {line}: strings with double underscores are not allowed")


def _seatbelt_profile(work: Path) -> str:
    target = str(work.resolve()).replace("\\", "\\\\").replace('"', '\\"')
    return (
        "(version 1)(allow default)(deny network*)(deny process-fork)(deny process-exec*)"
        f'(allow process-exec (literal "{sys.executable}") (literal "{Path(sys.executable).resolve()}"))'
        f'(deny file-write*)(allow file-write* (subpath "{target}") (literal "/dev/null"))'
    )


def isolation_level() -> dict[str, Any]:
    seatbelt = sys.platform == "darwin" and shutil.which("sandbox-exec") is not None
    return {
        "ast_allow_list": True,
        "separate_process": True,
        "cpu_and_time_limits": True,
        "network_blocked_by_os": seatbelt,
        "file_writes_blocked_by_os": seatbelt,
    }


def _run(
    request: dict[str, Any], frames: list[pd.DataFrame], timeout: float
) -> tuple[dict[str, Any], list[pd.Series]]:
    with tempfile.TemporaryDirectory(prefix="qrp-sandbox-") as tmp:
        work = Path(tmp).resolve()
        request = {**request, "datasets": len(frames), "cpu_seconds": max(int(timeout), 1)}
        (work / "request.json").write_text(json.dumps(request))
        for i, frame in enumerate(frames):
            frame.to_parquet(work / f"data_{i}.parquet")
        command = [
            sys.executable,
            "-I",
            "-X",
            "utf8",
            "-m",
            "qrp.research.sandbox_worker",
            str(work),
        ]
        if isolation_level()["network_blocked_by_os"]:
            command = ["/usr/bin/sandbox-exec", "-p", _seatbelt_profile(work), *command]
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(work),
            "TMPDIR": str(work),
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "QRP_DATA_DIR": str(work),
        }
        try:
            done = subprocess.run(  # noqa: S603
                command,
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout + 15,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise SandboxError(f"the code did not finish within {timeout:.0f} seconds") from exc
        path = work / "response.json"
        if not path.exists():
            if done.returncode in (-24, -9, 152, 137):
                raise SandboxError(f"the code used more than {timeout:.0f} seconds of CPU time")
            detail = done.stderr.strip().splitlines()[-1:] or [f"exit code {done.returncode}"]
            raise SandboxError(f"the sandbox failed: {detail[0][:300]}")
        response = json.loads(path.read_text())
        outputs = []
        if response.get("ok") and request["mode"] == "strategy":
            outputs = [
                pd.read_parquet(work / f"out_{i}.parquet")["target"] for i in range(len(frames))
            ]
        return response, outputs


def run_strategy_many(code: str, bars: list[Bars], params: dict[str, Any]) -> list[pd.Series]:
    """Evaluate `generate(bars, params)` on several datasets inside one process."""
    check_code(code)
    timeout = get_settings().sandbox_timeout_s
    response, outputs = _run(
        {"mode": "strategy", "code": code, "params": params}, [b.frame for b in bars], timeout
    )
    if not response["ok"]:
        raise SandboxError(response["error"])
    result = []
    for series, b in zip(outputs, bars, strict=True):
        series.index = b.frame.index
        result.append(series)
    return result


def run_strategy(code: str, bars: Bars, params: dict[str, Any]) -> pd.Series:
    return run_strategy_many(code, [bars], params)[0]


def run_notebook(cells: list[str], bars: list[Bars], *, seed: int = 0) -> dict[str, Any]:
    """Run every cell, in order, in a fresh process.

    There is no hidden state: the output depends only on the cells, the datasets and the seed.
    """
    for n, cell in enumerate(cells, 1):
        try:
            check_code(cell)
        except SandboxError as exc:
            raise SandboxError(f"cell {n}, {exc}") from exc
    meta = [{"symbol": b.symbol, "ppy": b.periods_per_year} for b in bars]
    request = {"mode": "notebook", "cells": cells, "meta": meta, "seed": seed}
    response, _ = _run(request, [b.frame for b in bars], get_settings().sandbox_timeout_s)
    return response
