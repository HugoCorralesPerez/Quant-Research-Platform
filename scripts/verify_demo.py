"""Recalculate the EUR/USD study with plain Python loops and compare it with the engine.

The calculation reads the bundled ECB file and shares no code with the platform, so an error in the
engine, the indicators or the metrics would show up as a difference. Run it after `qrp seed`:

    uv run python scripts/verify_demo.py
"""

from __future__ import annotations

import csv
import math
import statistics
import sys
from datetime import date
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAST, SLOW, COST, CAPITAL = 50, 200, 0.0001, 100_000.0
PERIODS_PER_YEAR = 256  # days with an ECB rate in a normal year
TOLERANCE = 1e-8


def read_prices() -> tuple[list[str], list[float]]:
    days, prices = [], []
    with (ROOT / "data/bundled/ecb_reference_rates.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["USD"] not in ("", "N/A"):
                days.append(row["Date"])
                prices.append(float(row["USD"]))
    order = sorted(range(len(days)), key=days.__getitem__)
    return [days[i] for i in order], [prices[i] for i in order]


def simulate(prices: list[float]) -> list[float]:
    """Account value at each close: decide at close t, fill at close t + 1, pay 1 + 1 bps.

    The order size uses the price of the decision, because the price of the fill is not known yet.
    If the price rose in between, the order is cut to what the cash can pay, costs included.
    """
    cash, units, wanted, ordered = CAPITAL, 0.0, 0, 0.0
    equity: list[float] = []
    position = 0
    for t, price in enumerate(prices):
        if wanted != position:
            if wanted:
                paid = price * (1 + COST) * (1 + COST)  # slippage, then commission
                units = min(ordered, cash / paid)
                cash -= units * paid
            else:
                cash += units * price * (1 - COST) * (1 - COST)
                units = 0.0
            position = wanted
        equity.append(cash + units * price)
        if t + 1 >= SLOW:
            fast = math.fsum(prices[t + 1 - FAST : t + 1]) / FAST
            slow = math.fsum(prices[t + 1 - SLOW : t + 1]) / SLOW
            wanted = 1 if fast > slow else 0
            ordered = equity[-1] / price
    return equity


def metrics(equity: list[float], years: float) -> dict[str, float]:
    returns = [b / a - 1 for a, b in pairwise(equity)]
    peak, worst = equity[0], 0.0
    for value in equity:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1)
    return {
        "total_return": equity[-1] / equity[0] - 1,
        "cagr": (equity[-1] / equity[0]) ** (1 / years) - 1,
        "sharpe": statistics.fmean(returns)
        / statistics.stdev(returns)
        * math.sqrt(PERIODS_PER_YEAR),
        "max_drawdown": worst,
    }


def engine() -> dict[str, float]:
    from qrp.experiments.runs import RUNS
    from qrp.services import get_services

    services = get_services()
    study = services.study_from_file()
    result, _ = RUNS["backtest"].execute(services.catalog, study.backtest)
    return {
        k: result["metrics"][k]["value"] for k in ("total_return", "cagr", "sharpe", "max_drawdown")
    }


def main() -> int:
    days, prices = read_prices()
    years = (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days / 365.25
    own, platform = metrics(simulate(prices), years), engine()
    print(f"{len(prices)} closes from {days[0]} to {days[-1]}\n")
    print(f"{'metric':<14}{'independent':>16}{'platform':>16}{'difference':>14}")
    worst = 0.0
    for name, value in own.items():
        gap = abs(value - platform[name])
        worst = max(worst, gap)
        print(f"{name:<14}{value:>16.8f}{platform[name]:>16.8f}{gap:>14.1e}")
    if worst > TOLERANCE:
        print("\nThe two calculations disagree.")
        return 1
    print("\nBoth calculations agree.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
