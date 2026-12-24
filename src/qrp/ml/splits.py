"""Time-ordered splits with purging."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

from qrp.core.errors import ConfigError


@dataclass(frozen=True)
class Fold:
    train: np.ndarray
    valid: np.ndarray


@dataclass(frozen=True)
class Plan:
    folds: list[Fold]
    development: np.ndarray  # everything that may be used before looking at the test set
    test: np.ndarray


def make_plan(
    n: int,
    horizon: int,
    *,
    n_folds: int = 5,
    test_fraction: float = 0.2,
    embargo: int = 0,
    mode: Literal["expanding", "rolling"] = "expanding",
    min_train: int = 250,
) -> Plan:
    """Walk-forward folds followed by an untouched test set.

    The label of row t ends at t + horizon. A training row is kept only if its label ends before the
    first evaluation row, which leaves a gap of `horizon` rows (plus the embargo). Without it,
    training labels would contain prices from the evaluation period. The last validation fold stops
    early for the same reason: models are chosen on it, so its labels must not reach the test set.
    """
    test_start = round(n * (1 - test_fraction))
    gap = horizon + embargo
    first_valid = test_start - ((test_start - min_train) // (n_folds + 1)) * n_folds
    size = (test_start - first_valid) // n_folds
    if size - gap < 20 or first_valid - gap < min_train // 2 or n - test_start < 20:
        raise ConfigError(
            "there are too few rows for these folds; use fewer folds or a longer period"
        )
    folds = []
    window = first_valid - gap
    for k in range(n_folds):
        start = first_valid + k * size
        stop = start + size if k < n_folds - 1 else test_start - gap
        train_stop = start - gap
        train_start = 0 if mode == "expanding" else max(0, train_stop - window)
        folds.append(Fold(np.arange(train_start, train_stop), np.arange(start, stop)))
    return Plan(folds, np.arange(0, test_start - gap), np.arange(test_start, n))
