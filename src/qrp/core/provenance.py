"""Identify the code and environment that produced a result."""

from __future__ import annotations

import platform
import subprocess
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from qrp import __version__

_LIBRARIES = ["numpy", "pandas", "scipy", "scikit-learn", "statsmodels"]
_REPO = Path(__file__).resolve().parents[3]


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=_REPO,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def code_version() -> dict[str, object]:
    """Package version, commit, and whether tracked source files differ from that commit."""
    commit = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain", "--untracked-files=no", "--", "src")
    return {
        "package": __version__,
        "commit": commit,
        "dirty": None if status is None else bool(status),
    }


@lru_cache(maxsize=1)
def environment() -> dict[str, str]:
    libs: dict[str, str] = {}
    for name in _LIBRARIES:
        try:
            libs[name] = version(name)
        except PackageNotFoundError:  # pragma: no cover
            libs[name] = "missing"
    return {"python": platform.python_version(), "platform": platform.platform(), **libs}
