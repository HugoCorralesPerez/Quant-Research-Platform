"""Custom code: it works, it is contained, and leaks are caught."""

from __future__ import annotations

import pandas as pd
import pytest

from qrp.core.errors import LookAheadError, SandboxError
from qrp.research.sandbox import check_code, isolation_level, run_notebook, run_strategy
from qrp.strategies.registry import StrategyRef, generate_targets
from qrp.validation.lookahead import audit, require_causal
from tests.conftest import random_bars

CROSS = """
def generate(bars, params):
    close = bars["close"]
    fast = close.rolling(params["fast"]).mean()
    slow = close.rolling(params["slow"]).mean()
    return (fast > slow).astype(float).where(slow.notna())
"""
LEAK = """
def generate(bars, params):
    return (bars["close"].shift(-1) > bars["close"]).astype(float)
"""


def test_python_strategy_equals_the_library_version() -> None:
    bars = random_bars(400)
    ref = StrategyRef(kind="python", id="mine", code=CROSS, params={"fast": 10, "slow": 40})
    native = generate_targets(StrategyRef(id="ma_crossover", params={"fast": 10, "slow": 40}), bars)
    pd.testing.assert_series_equal(
        generate_targets(ref, bars), native, check_names=False, check_freq=False
    )
    assert audit(ref, bars, cuts=3).passed


def test_leaking_code_is_rejected() -> None:
    with pytest.raises(LookAheadError):
        require_causal(StrategyRef(kind="python", id="leak", code=LEAK), random_bars(200))


@pytest.mark.parametrize(
    "code",
    [
        "import os",
        "import subprocess",
        "from os import path",
        "open('x')",
        "eval('1')",
        "().__class__",
        "getattr(np, 'x')",
        "pd.read_csv('/etc/passwd')",
        "bars.to_csv('x')",
        "np.load('x')",
        "bars.eval('close')",
        "x = '__class__'",
        "import numpy.ctypeslib",
        "from numpy import load",
        "np.lib",
        "def f(:",
        "globals()",
    ],
)
def test_static_rules(code: str) -> None:
    with pytest.raises(SandboxError):
        check_code(code)


def test_errors_name_the_line() -> None:
    with pytest.raises(SandboxError, match="line 4"):
        run_strategy(
            "\ndef generate(bars, params):\n    x = 1\n    return bars['missing']\n",
            random_bars(50),
            {},
        )


def test_infinite_loop_is_stopped(monkeypatch) -> None:
    from qrp.config import get_settings

    monkeypatch.setattr(get_settings(), "sandbox_timeout_s", 1.0)
    with pytest.raises(SandboxError, match=r"CPU time|did not finish"):
        run_strategy(
            "def generate(bars, params):\n    while True:\n        pass\n", random_bars(50), {}
        )


@pytest.mark.skipif(not isolation_level()["network_blocked_by_os"], reason="needs sandbox-exec")
def test_the_operating_system_blocks_network_and_writes(tmp_path) -> None:
    """Bypass the static check on purpose: the second layer must hold by itself."""
    import subprocess
    import sys

    from qrp.research.sandbox import _seatbelt_profile

    inside, outside = tmp_path / "in", tmp_path / "out"
    inside.mkdir()
    outside.mkdir()
    script = (
        "import socket\n"
        f"open({str(inside / 'ok')!r}, 'w').close()\n"
        "for action in (\n"
        f"    lambda: open({str(outside / 'bad')!r}, 'w'),\n"
        "    lambda: socket.create_connection(('127.0.0.1', 9), 1),\n"
        "):\n"
        "    try:\n"
        "        action()\n"
        "    except PermissionError:\n"
        "        print('blocked')\n"
    )
    out = subprocess.run(
        [
            "/usr/bin/sandbox-exec",
            "-p",
            _seatbelt_profile(inside),
            sys.executable,
            "-I",
            "-c",
            script,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.stdout.split() == ["blocked", "blocked"], out.stderr
    assert (inside / "ok").exists()
    assert not (outside / "bad").exists()


def test_notebook_shares_state_between_cells_and_is_reproducible() -> None:
    cells = [
        "r = returns(bars['close'])\nprint(len(r))",
        "show(summary(r, ppy['RND']), 'Moments')\nchart(bars['close'], 'Price')\nfloat(rng.normal())",
        "autocorrelation(r, 5)",
    ]
    a, b = (run_notebook(cells, [random_bars(300)], seed=3) for _ in range(2))
    assert a == b
    assert a["ok"]
    assert a["cells"][0]["stdout"] == "300\n"
    assert [o["type"] for o in a["cells"][1]["outputs"]] == ["table", "chart", "text"]
    assert a["cells"][2]["outputs"][0]["columns"] == ["lag", "acf", "band_95", "ljung_box_p"]


def test_a_failing_cell_stops_the_notebook() -> None:
    out = run_notebook(["x = 1", "1 / 0", "x"], [random_bars(30)])
    assert [c["status"] for c in out["cells"]] == ["ok", "error", "skipped"]
    assert "ZeroDivisionError" in out["cells"][1]["error"]
