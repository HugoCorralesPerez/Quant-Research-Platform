"""Everything that defines a backtest. The configuration alone is enough to run it again."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from qrp.core.types import Frequency
from qrp.strategies.registry import StrategyRef

Pct = Annotated[float, Field(gt=0, le=1)]


class Execution(StrEnum):
    """When an order decided at the close of bar t is filled."""

    NEXT_OPEN = "next_open"  # open of bar t+1
    NEXT_CLOSE = "next_close"  # close of bar t+1
    SAME_CLOSE = "same_close"  # close of bar t: assumes the close is known before it happens


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Costs(_Model):
    commission_bps: float = Field(
        1.0, ge=0, le=1000, description="Share of traded value, in basis points"
    )
    commission_fixed: float = Field(0.0, ge=0, description="Per order")
    commission_min: float = Field(0.0, ge=0, description="Minimum per order")
    slippage_bps: float = Field(
        1.0, ge=0, le=1000, description="Adverse move against the reference price"
    )
    cash_rate: float = Field(0.0, ge=0, le=1, description="Annual interest on idle cash")
    margin_rate: float = Field(0.0, ge=0, le=1, description="Annual interest on borrowed cash")
    borrow_rate: float = Field(
        0.0, ge=0, le=1, description="Annual cost of borrowing sold-short assets"
    )

    @property
    def is_free(self) -> bool:
        return not (
            self.commission_bps or self.commission_fixed or self.commission_min or self.slippage_bps
        )


class Sizing(_Model):
    method: Literal[
        "percent_equity", "fixed_notional", "fixed_units", "volatility_target", "risk_per_trade"
    ] = "percent_equity"
    value: float = Field(
        1.0, gt=0, description="Fraction, amount, units, annual volatility or risk fraction"
    )
    vol_window: int = Field(20, ge=5, le=500)
    max_leverage: float = Field(
        1.0, gt=0, le=10, description="Gross exposure limit as a multiple of equity"
    )
    integer_units: bool = False
    rebalance_every: int | None = Field(
        None, ge=1, description="None trades only when the target changes"
    )
    rebalance_tolerance: float = Field(
        0.0, ge=0, le=1, description="Ignore weight changes smaller than this"
    )


class RiskRules(_Model):
    stop_loss: Pct | None = None
    take_profit: Annotated[float, Field(gt=0, le=10)] | None = None
    trailing_stop: Pct | None = None
    max_holding_bars: Annotated[int, Field(ge=1)] | None = None
    max_position_weight: Annotated[float, Field(gt=0, le=10)] | None = None
    max_drawdown: Pct | None = Field(
        None, description="Liquidate and stop trading beyond this drawdown"
    )
    intrabar_policy: Literal["pessimistic", "optimistic"] = "pessimistic"

    @property
    def has_price_exits(self) -> bool:
        return any(x is not None for x in (self.stop_loss, self.take_profit, self.trailing_stop))


class BacktestConfig(_Model):
    datasets: list[int] = Field(min_length=1, max_length=30, description="Dataset version ids")
    strategy: StrategyRef = Field(default_factory=StrategyRef)
    start: str | None = None
    end: str | None = None
    frequency: Frequency | None = Field(None, description="Resample to this frequency first")
    use_adjusted: bool = Field(False, description="Convert to total-return prices using adj_close")
    initial_capital: float = Field(100_000.0, gt=0)
    execution: Execution = Execution.NEXT_OPEN
    costs: Costs = Field(default_factory=Costs)
    sizing: Sizing = Field(default_factory=Sizing)
    risk: RiskRules = Field(default_factory=RiskRules)
    benchmark: int | None = Field(
        None, description="Dataset version to hold; None holds the traded assets"
    )
    risk_free_rate: float = Field(0.0, ge=-0.1, le=1)
    allow_same_close: bool = Field(
        False, description="Accept the look-ahead assumption of same_close"
    )
    allow_failed_quality: bool = False
    allow_mixed_basis: bool = False

    @model_validator(mode="after")
    def _coherent(self) -> BacktestConfig:
        if self.execution is Execution.SAME_CLOSE and not self.allow_same_close:
            raise ValueError(
                "same_close fills at the price that produced the signal; set allow_same_close to accept that assumption"
            )
        if self.sizing.method == "risk_per_trade" and self.risk.stop_loss is None:
            raise ValueError("risk_per_trade sizing needs a stop loss")
        if (
            self.sizing.method in {"percent_equity"}
            and self.sizing.value > self.sizing.max_leverage
        ):
            raise ValueError("the position size exceeds the maximum leverage")
        if self.start and self.end and self.start > self.end:
            raise ValueError("the start date is after the end date")
        if len(set(self.datasets)) != len(self.datasets):
            raise ValueError("a dataset is repeated")
        return self
