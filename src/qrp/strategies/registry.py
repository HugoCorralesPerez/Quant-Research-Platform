"""One entry point for library, rule-based and Python strategies."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, model_validator

from qrp.core.errors import ConfigError
from qrp.core.types import Bars
from qrp.indicators.registry import INDICATORS, compute, resolve_params
from qrp.strategies.library import STRATEGIES
from qrp.strategies.rules import RuleStrategy


class StrategyRef(BaseModel):
    """A strategy and its parameters, in a form that can be stored and run again."""

    kind: Literal["library", "rules", "python"] = "library"
    id: str = "buy_and_hold"
    name: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    rules: RuleStrategy | None = None
    code: str | None = Field(default=None, max_length=50_000)

    @model_validator(mode="after")
    def _complete(self) -> StrategyRef:
        if self.kind == "library" and self.id not in STRATEGIES:
            raise ValueError(f"unknown strategy {self.id!r}")
        if self.kind == "rules" and self.rules is None:
            raise ValueError("a rule-based strategy needs its rules")
        if self.kind == "python" and not self.code:
            raise ValueError("a Python strategy needs its code")
        return self

    @property
    def label(self) -> str:
        if self.name:
            return self.name
        return STRATEGIES[self.id].name if self.kind == "library" else self.id

    def with_params(self, params: dict[str, Any]) -> StrategyRef:
        return self.model_copy(update={"params": {**self.params, **params}})


def library_params(ref: StrategyRef) -> dict[str, Any]:
    spec = STRATEGIES[ref.id]
    params = resolve_params(spec.params, ref.params)
    problem = spec.check(params)
    if problem:
        raise ConfigError(problem)
    return params


def effective_params(ref: StrategyRef) -> dict[str, Any]:
    """The values that a run uses, including the defaults that the settings leave out."""
    return library_params(ref) if ref.kind == "library" else dict(ref.params)


def strategy_warmup(ref: StrategyRef) -> int:
    """Bars before the strategy can have an opinion."""
    if ref.kind == "library":
        return int(STRATEGIES[ref.id].warmup(library_params(ref)))
    if ref.kind == "rules":
        assert ref.rules is not None
        return ref.rules.with_params(ref.params).warmup()
    return int(ref.params.get("warmup", 0))


# Outputs of overlay indicators that are not prices.
_OFF_PRICE_SCALE = {"percent_b", "bandwidth"}


def strategy_overlays(ref: StrategyRef, bars: Bars) -> dict[str, pd.Series]:
    """Lines worth drawing over the price: the averages, bands or channels behind the signals."""
    out: dict[str, pd.Series] = {}
    if ref.kind == "library":
        p = library_params(ref)
        if ref.id == "ma_crossover":
            kind = "ema" if p["use_ema"] else "sma"
            for name in ("fast", "slow"):
                line = compute(bars, kind, {"n": p[name]}).iloc[:, 0]
                out[f"{kind.upper()} {p[name]}"] = line
        elif ref.id == "bollinger_reversion":
            bands = compute(bars, "bollinger", {"n": p["n"], "k": p["k"]})
            out = {f"{c.capitalize()} band": bands[c] for c in ("upper", "middle", "lower")}
    elif ref.kind == "rules":
        assert ref.rules is not None
        for item in ref.rules.with_params(ref.params).indicators:
            if INDICATORS[item.type].overlay:
                frame = compute(bars, item.type, item.params)
                for c in [c for c in frame if c not in _OFF_PRICE_SCALE]:
                    out[item.id if frame.shape[1] == 1 else f"{item.id}.{c}"] = frame[c]
    return out


def generate_targets(ref: StrategyRef, bars: Bars) -> pd.Series:
    """Target position in [-1, 1] for every bar, aligned on the bars."""
    if ref.kind == "library":
        raw = STRATEGIES[ref.id].generate(bars, library_params(ref))
    elif ref.kind == "rules":
        assert ref.rules is not None
        raw = ref.rules.with_params(ref.params).generate(bars)
    else:
        from qrp.research.sandbox import run_strategy  # lazy: starts subprocesses

        assert ref.code is not None
        raw = run_strategy(ref.code, bars, ref.params)
    return validate_targets(raw, bars)


def validate_targets(raw: pd.Series, bars: Bars) -> pd.Series:
    if len(raw) != len(bars) or not raw.index.equals(bars.frame.index):
        raise ConfigError("the strategy must return one target per bar, on the same index")
    values = raw.to_numpy(dtype=float)
    if np.isinf(values).any() or np.nanmax(np.abs(values), initial=0.0) > 1.0 + 1e-12:
        raise ConfigError("targets must be between -1 and 1")
    return raw.astype(float)
