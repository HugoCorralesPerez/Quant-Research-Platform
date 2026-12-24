"""Strategies built from declarative rules, without writing code."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

import pandas as pd
from pydantic import BaseModel, Field, field_validator, model_validator

from qrp.core.errors import ConfigError
from qrp.core.types import Bars
from qrp.indicators.registry import INDICATORS, compute, resolve_params, warmup
from qrp.strategies.base import crosses_above, crosses_below, hold_between

PRICES = ("open", "high", "low", "close", "volume")


class IndicatorDef(BaseModel):
    id: str = Field(description="Name used by the conditions, for example fast")
    type: str
    params: dict[str, float] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _identifier(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", v) or v in PRICES:
            raise ValueError("use lowercase letters, digits and underscores, and avoid price names")
        return v

    @field_validator("type")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in INDICATORS:
            raise ValueError(f"unknown indicator {v!r}")
        return v


class Operand(BaseModel):
    """A price field, an indicator output (`fast` or `bands.lower`) or a number."""

    ref: str | None = None
    value: float | None = None
    lag: Annotated[int, Field(ge=0, le=500)] = 0  # negative lags would read the future

    @model_validator(mode="after")
    def _one_of(self) -> Operand:
        if (self.ref is None) == (self.value is None):
            raise ValueError("an operand is either a reference or a number")
        return self


class Condition(BaseModel):
    left: Operand
    op: Literal["gt", "lt", "crosses_above", "crosses_below"]
    right: Operand


class RuleGroup(BaseModel):
    mode: Literal["all", "any"] = "all"
    conditions: list[Condition] = Field(min_length=1, max_length=12)


class RuleStrategy(BaseModel):
    indicators: list[IndicatorDef] = Field(default_factory=list, max_length=12)
    entry_long: RuleGroup | None = None
    exit_long: RuleGroup | None = None
    entry_short: RuleGroup | None = None
    exit_short: RuleGroup | None = None

    @model_validator(mode="after")
    def _check(self) -> RuleStrategy:
        if not self.entry_long and not self.entry_short:
            raise ValueError("define at least one entry rule")
        if bool(self.entry_long) != bool(self.exit_long):
            raise ValueError("long entries need an exit rule, and the other way round")
        if bool(self.entry_short) != bool(self.exit_short):
            raise ValueError("short entries need an exit rule, and the other way round")
        ids = [i.id for i in self.indicators]
        if len(ids) != len(set(ids)):
            raise ValueError("indicator names must be unique")
        known = {i.id: INDICATORS[i.type].outputs for i in self.indicators}
        for group in (self.entry_long, self.exit_long, self.entry_short, self.exit_short):
            for condition in group.conditions if group else []:
                for operand in (condition.left, condition.right):
                    if operand.ref is None or operand.ref in PRICES:
                        continue
                    name, _, output = operand.ref.partition(".")
                    if name not in known:
                        raise ValueError(f"{operand.ref!r} does not match any indicator")
                    if output and output not in known[name]:
                        raise ValueError(f"{name} has no output {output!r}; use {known[name]}")
        return self

    def with_params(self, params: dict[str, Any]) -> RuleStrategy:
        """Override indicator parameters given as `name.parameter`, used by parameter sweeps."""
        if not params:
            return self
        clone = self.model_copy(deep=True)
        by_id = {i.id: i for i in clone.indicators}
        for key, value in params.items():
            name, _, param = key.partition(".")
            if name not in by_id or not param:
                raise ConfigError(f"unknown rule parameter {key!r}")
            by_id[name].params[param] = float(value)
        return clone

    def warmup(self) -> int:
        lags = [
            operand.lag
            for g in (self.entry_long, self.exit_long, self.entry_short, self.exit_short)
            if g
            for c in g.conditions
            for operand in (c.left, c.right)
        ]
        base = max([warmup(i.type, dict(i.params)) for i in self.indicators], default=1)
        return base + max(lags, default=0) + 1

    def generate(self, bars: Bars) -> pd.Series:
        columns: dict[str, pd.Series] = {c: bars.frame[c] for c in PRICES}
        for item in self.indicators:
            resolve_params(INDICATORS[item.type].params, dict(item.params))
            out = compute(bars, item.type, dict(item.params))
            columns[item.id] = out.iloc[:, 0]
            for name in out.columns:
                columns[f"{item.id}.{name}"] = out[name]

        used: list[pd.Series] = []

        def operand(o: Operand) -> pd.Series:
            if o.ref is None:
                return pd.Series(float(o.value or 0.0), index=bars.index)
            if o.ref in ("open", "high", "low") and bars.close_only:
                raise ConfigError(f"{bars.symbol} only has closes; the rules use {o.ref}")
            series = columns[o.ref].shift(o.lag)
            used.append(series)
            return series

        def evaluate(group: RuleGroup) -> pd.Series:
            parts = []
            for c in group.conditions:
                a, b = operand(c.left), operand(c.right)
                parts.append(
                    a > b
                    if c.op == "gt"
                    else a < b
                    if c.op == "lt"
                    else crosses_above(a, b)
                    if c.op == "crosses_above"
                    else crosses_below(a, b)
                )
            frame = pd.concat(parts, axis=1)
            return frame.all(axis=1) if group.mode == "all" else frame.any(axis=1)

        groups = {
            name: evaluate(g)
            for name, g in (
                ("entry_long", self.entry_long),
                ("exit_long", self.exit_long),
                ("entry_short", self.entry_short),
                ("exit_short", self.exit_short),
            )
            if g
        }
        defined = (
            pd.concat(used, axis=1).notna().all(axis=1)
            if used
            else pd.Series(True, index=bars.index)
        )
        signal = pd.Series(0.0, index=bars.index)
        if "entry_long" in groups:
            signal = signal + hold_between(groups["entry_long"], groups["exit_long"], defined)
        if "entry_short" in groups:
            signal = signal - hold_between(groups["entry_short"], groups["exit_short"], defined)
        return signal
