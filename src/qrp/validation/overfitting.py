"""Probability of backtest overfitting."""

from __future__ import annotations

from itertools import combinations
from typing import Any

import numpy as np
from scipy import stats

from qrp.analytics.metrics import period_rate


def probability_of_overfitting(
    returns: np.ndarray, ppy: float, rf: float = 0.0, blocks: int = 12
) -> dict[str, Any] | None:
    """Combinatorially symmetric cross-validation (Bailey, Borwein, López de Prado and Zhu, 2017).

    The history is cut into `blocks` pieces. For every way of using half of them as in-sample, the
    best configuration is picked there and ranked on the other half. PBO is the share of splits in
    which that pick lands in the bottom half out of sample.

    `returns` has one row per configuration and one column per bar.
    """
    n, t = returns.shape
    if n < 2 or t < blocks * 10:
        return None
    size = t // blocks
    excess = returns[:, : size * blocks] - period_rate(rf, ppy)
    parts = excess.reshape(n, blocks, size)
    # Sums per block are enough to rebuild the mean and variance of any union of blocks.
    s1, s2 = parts.sum(axis=2), (parts**2).sum(axis=2)
    half = blocks // 2
    logits = []
    count = half * size

    def sharpe(rows: list[int]) -> np.ndarray:
        a, b = s1[:, rows].sum(axis=1), s2[:, rows].sum(axis=1)
        mean = a / count
        variance = (b - count * mean**2) / (count - 1)
        return np.divide(
            mean, np.sqrt(np.maximum(variance, 0)), out=np.zeros(n), where=variance > 1e-18
        )

    for chosen in combinations(range(blocks), half):
        rest = [i for i in range(blocks) if i not in chosen]
        best = int(np.argmax(sharpe(list(chosen))))
        rank = stats.rankdata(sharpe(rest))[best] / (n + 1)
        logits.append(np.log(rank / (1 - rank)))
    values = np.array(logits)
    return {
        "pbo": float(np.mean(values <= 0)),
        "splits": len(values),
        "median_logit": float(np.median(values)),
    }
