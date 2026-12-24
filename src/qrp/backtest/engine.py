"""Event-driven backtesting engine.

Timeline of bar t
-----------------
1. Financing accrues on the balances held since the previous close.
2. Orders sent after the close of t-1 fill at the open of t (`next_open`).
3. Stops and targets are checked against the high and low of t, for positions already open.
4. Orders sent after the close of t-1 fill at the close of t (`next_close`).
5. The portfolio is valued at the close of t.
6. The strategy target for t, which may use everything up to that close, becomes an order.

Signals, orders and fills are separate records, so any trade can be traced back to the bar whose
information caused it. docs/BACKTESTING_METHODOLOGY.md explains the assumptions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from qrp.backtest.config import Costs, Execution, RiskRules, Sizing
from qrp.core.errors import ConfigError

_EPS = 1e-12


@dataclass
class Panel:
    """Prices of N assets on one time axis. NaN marks bars where an asset did not trade."""

    index: pd.DatetimeIndex
    symbols: list[str]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    close_only: list[bool]
    ppy: float

    @property
    def shape(self) -> tuple[int, int]:
        return self.close.shape[0], self.close.shape[1]


@dataclass
class Order:
    id: int
    asset: int
    signal_bar: int
    target_qty: float
    reason: str
    status: str = "pending"  # filled | clipped | cancelled | expired
    fill_bar: int | None = None
    note: str = ""


@dataclass
class Fill:
    order_id: int
    asset: int
    bar: int
    qty: float  # signed
    reference: float
    price: float
    commission: float
    slippage: float
    reason: str


@dataclass
class Trade:
    """A round trip, from flat to flat. Scaling in or out stays inside the same trade."""

    asset: int
    direction: int
    entry_bar: int
    exit_bar: int | None = None
    max_qty: float = 0.0
    entry_value: float = 0.0  # at reference prices, before slippage
    entry_qty: float = 0.0
    exit_value: float = 0.0
    exit_qty: float = 0.0
    commission: float = 0.0
    slippage: float = 0.0
    exit_reason: str = ""
    mfe: float = 0.0
    mae: float = 0.0

    @property
    def avg_entry(self) -> float:
        return self.entry_value / self.entry_qty

    @property
    def avg_exit(self) -> float:
        return self.exit_value / self.exit_qty if self.exit_qty else math.nan

    @property
    def gross_pnl(self) -> float:
        return self.direction * (self.exit_value - self.entry_value)

    @property
    def net_pnl(self) -> float:
        return self.gross_pnl - self.commission - self.slippage


@dataclass
class EngineResult:
    index: pd.DatetimeIndex
    symbols: list[str]
    equity: np.ndarray
    cash: np.ndarray
    quantity: np.ndarray  # (T, N) at the close
    weights: np.ndarray  # (T, N)
    commission: np.ndarray  # per bar
    slippage: np.ndarray
    financing: np.ndarray  # per bar, negative is a cost
    turnover: np.ndarray  # traded value / equity, per bar
    orders: list[Order]
    fills: list[Fill]
    trades: list[Trade]
    open_trades: list[Trade]
    events: list[dict[str, Any]] = field(default_factory=list)
    ambiguous_bars: int = 0
    ruined: bool = False
    halted_bar: int | None = None

    @property
    def gross_exposure(self) -> np.ndarray:
        return np.abs(self.weights).sum(axis=1)

    @property
    def net_exposure(self) -> np.ndarray:
        return self.weights.sum(axis=1)


def _realised_vol(close: np.ndarray, window: int, ppy: float) -> np.ndarray:
    """Annualised volatility of log returns over the last `window` returns, known at the close."""
    out = np.full(close.shape, np.nan)
    for j in range(close.shape[1]):
        s = pd.Series(close[:, j]).dropna()
        r = np.log(s).diff()
        out[s.index.to_numpy(), j] = (
            r.rolling(window, min_periods=window).std() * math.sqrt(ppy)
        ).to_numpy()
    return out


class Engine:
    def __init__(
        self,
        panel: Panel,
        targets: np.ndarray,
        *,
        capital: float,
        execution: Execution,
        costs: Costs,
        sizing: Sizing,
        risk: RiskRules,
        start: int = 0,
    ) -> None:
        t, n = panel.shape
        if targets.shape != (t, n):
            raise ConfigError("targets and prices do not have the same shape")
        if execution is Execution.NEXT_OPEN and any(panel.close_only):
            raise ConfigError(
                "next_open needs opening prices, and this data only has one price per bar; use next_close"
            )
        self.p, self.targets, self.start = panel, targets, start
        self.capital, self.execution = float(capital), execution
        self.costs, self.sizing, self.risk = costs, sizing, risk
        self.n = n
        self.slip = costs.slippage_bps / 1e4
        self.fee = costs.commission_bps / 1e4
        # Plain lists: scalar access is several times faster than on arrays.
        self.o, self.h = panel.open.tolist(), panel.high.tolist()
        self.l, self.c = panel.low.tolist(), panel.close.tolist()
        self.tg = targets.tolist()
        self.vol = (
            _realised_vol(panel.close, sizing.vol_window, panel.ppy).tolist()
            if sizing.method == "volatility_target"
            else None
        )

        self.cash = self.capital
        self.qty = [0.0] * n
        self.last = [math.nan] * n  # last known price
        self.pending: list[Order | None] = [None] * n
        self.trade: list[Trade | None] = [None] * n
        self.watermark = [math.nan] * n  # best price since entry, up to the previous bar
        self.locked = [0] * n  # direction blocked after a risk exit
        self.acted: list[float] = [0.0] * n  # last target turned into an order
        self.since = [0] * n  # bars since the last rebalance

        self.orders: list[Order] = []
        self.fills: list[Fill] = []
        self.trades: list[Trade] = []
        self.events: list[dict[str, Any]] = []
        self.ambiguous = 0
        self.bar_commission = self.bar_slippage = self.bar_traded = 0.0

    # -- accounting ------------------------------------------------------------------------------

    def _equity(self, prices: list[float] | None = None) -> float:
        prices = prices or self.last
        return self.cash + sum(q * p for q, p in zip(self.qty, prices, strict=True) if q)

    def _commission(self, value: float) -> float:
        if value <= 0:
            return 0.0
        return max(self.costs.commission_min, self.costs.commission_fixed + self.fee * value)

    def _max_increase(self, j: int, reference: float, price: float) -> float:
        """Units that can be added to asset j without breaching the leverage limit after costs."""
        marks = [reference if k == j else p for k, p in enumerate(self.last)]
        equity = self._equity(marks)
        gross = sum(abs(q) * p for q, p in zip(self.qty, marks, strict=True) if q)
        room = self.sizing.max_leverage * equity - gross
        units = (room - self.costs.commission_fixed) / (price * (1.0 + self.fee))
        if units > 0 and self._commission(units * price) <= self.costs.commission_min:
            units = (room - self.costs.commission_min) / price
        return max(units, 0.0)

    def _book(
        self,
        order_id: int,
        j: int,
        t: int,
        delta: float,
        reference: float,
        reason: str,
        *,
        slip: bool,
    ) -> None:
        """Execute `delta` units. A fill that crosses zero closes one trade and opens another."""
        side = 1.0 if delta > 0 else -1.0
        price = reference * (1.0 + side * self.slip) if slip else reference
        value = abs(delta) * price
        commission = self._commission(value)
        slippage = abs(delta) * abs(price - reference)
        self.cash -= delta * price + commission
        self.fills.append(
            Fill(order_id, j, t, delta, reference, price, commission, slippage, reason)
        )
        self.bar_commission += commission
        self.bar_slippage += slippage
        self.bar_traded += value

        remaining = delta
        held = self.qty[j]
        trade = self.trade[j]
        if held and held * delta < 0:
            closing = min(abs(delta), abs(held))
            share = closing / abs(delta)
            assert trade is not None
            trade.exit_value += closing * reference
            trade.exit_qty += closing
            trade.commission += commission * share
            trade.slippage += slippage * share
            held += side * closing
            remaining = side * (abs(delta) - closing)
            if abs(held) <= _EPS * max(1.0, trade.max_qty):
                held = 0.0
                trade.exit_bar, trade.exit_reason = t, reason
                self.trades.append(trade)
                self.trade[j] = trade = None
        if abs(remaining) > _EPS * max(1.0, abs(delta)):
            share = abs(remaining) / abs(delta)
            if trade is None:
                trade = self.trade[j] = Trade(j, 1 if remaining > 0 else -1, t)
                self.watermark[j] = reference
            trade.entry_value += abs(remaining) * reference
            trade.entry_qty += abs(remaining)
            trade.commission += commission * share
            trade.slippage += slippage * share
            held += remaining
            trade.max_qty = max(trade.max_qty, abs(held))
        self.qty[j] = held

    # -- orders ----------------------------------------------------------------------------------

    def _submit(self, j: int, t: int, target_qty: float, reason: str) -> Order:
        old = self.pending[j]
        if old is not None:
            old.status, old.note = "cancelled", "replaced by a newer order"
        order = Order(len(self.orders), j, t, target_qty, reason)
        self.orders.append(order)
        self.pending[j] = order
        return order

    def _fill_pending(self, t: int, prices: list[float]) -> None:
        """Fill what can be filled at `prices`. Reductions go first because they release cash."""
        ready: list[tuple[bool, int, Order]] = []
        for j, order in enumerate(self.pending):
            if order is None or prices[j] != prices[j]:
                continue  # no bar for this asset: the order waits
            held = self.qty[j]
            increases = abs(order.target_qty) > abs(held) or order.target_qty * held < 0
            ready.append((increases, j, order))
        if not ready:
            return
        for j, price in enumerate(prices):
            if price == price:
                self.last[j] = price
        ready.sort(key=lambda x: (x[0], x[1]))
        for _, j, order in ready:
            self.pending[j] = None
            reference = prices[j]
            held = self.qty[j]
            delta = order.target_qty - held
            if abs(delta) * reference < 1e-9:
                order.status, order.note = "cancelled", "the position already matches"
                continue
            order.fill_bar = t
            order.status = "filled"
            reduce = 0.0
            if held and held * delta < 0:
                reduce = math.copysign(min(abs(delta), abs(held)), delta)
            grow = delta - reduce
            if grow and self.sizing.max_leverage:
                side = 1.0 if delta > 0 else -1.0
                price = reference * (1.0 + side * self.slip)
                saved_cash, saved_qty = self.cash, self.qty[j]
                if reduce:  # room available once the opposite position is gone
                    self.cash -= reduce * price + self._commission(abs(reduce) * price)
                    self.qty[j] = held + reduce
                room = self._max_increase(j, reference, price)
                self.cash, self.qty[j] = saved_cash, saved_qty
                if self.sizing.integer_units:
                    room = math.floor(room + 1e-9)
                if abs(grow) > room * (1 + 1e-12):
                    order.status = "clipped"
                    order.note = (
                        f"reduced from {abs(grow):.6g} to {room:.6g} units by the leverage limit"
                    )
                    grow = math.copysign(room, grow)
            delta = reduce + grow
            if abs(delta) * reference < 1e-9:
                order.status, order.note = "cancelled", "there is no capital available"
                continue
            self._book(order.id, j, t, delta, reference, order.reason, slip=True)

    def _risk_exit(self, j: int, t: int, reference: float, reason: str, *, slip: bool) -> None:
        """Stop or target filled inside bar t."""
        old = self.pending[j]
        held = self.qty[j]
        if old is not None and old.target_qty * held > 0:
            old.status, old.note = "cancelled", f"{reason} closed the position first"
            self.pending[j] = None
        order = Order(len(self.orders), j, t, 0.0, reason, "filled", t, "resting order")
        self.orders.append(order)
        self.locked[j] = 1 if held > 0 else -1
        self._book(order.id, j, t, -held, reference, reason, slip=slip)

    # -- risk ------------------------------------------------------------------------------------

    def _levels(self, j: int) -> tuple[float, float, str]:
        """Stop price, target price and which rule sets the stop."""
        trade = self.trade[j]
        assert trade is not None
        d, entry, r = trade.direction, trade.avg_entry, self.risk
        stop, reason = -math.inf * d, "stop_loss"
        if r.stop_loss is not None:
            stop = entry * (1 - d * r.stop_loss)
        if r.trailing_stop is not None:
            trail = self.watermark[j] * (1 - d * r.trailing_stop)
            if d * trail > d * stop:
                stop, reason = trail, "trailing_stop"
        target = entry * (1 + d * r.take_profit) if r.take_profit is not None else math.inf * d
        return stop, target, reason

    def _check_intrabar(self, t: int, j: int, opened_now: bool) -> None:
        d = 1 if self.qty[j] > 0 else -1
        stop, target, reason = self._levels(j)
        o, h, low = self.o[t][j], self.h[t][j], self.l[t][j]
        if not opened_now:  # a gap fills at the open, not at the level that was jumped over
            if d * o <= d * stop:
                self._risk_exit(j, t, o, reason, slip=True)
                return
            if d * o >= d * target:
                self._risk_exit(j, t, o, "take_profit", slip=False)
                return
        worst, best = (low, h) if d > 0 else (h, low)
        hit_stop, hit_target = d * worst <= d * stop, d * best >= d * target
        if hit_stop and hit_target:
            # One bar cannot tell which level was reached first.
            self.ambiguous += 1
            self.events.append({"bar": t, "type": "ambiguous_bar", "asset": j})
            hit_target = self.risk.intrabar_policy == "optimistic"
            hit_stop = not hit_target
        if hit_stop:
            self._risk_exit(j, t, stop, reason, slip=True)
        elif hit_target:
            self._risk_exit(
                j, t, target, "take_profit", slip=False
            )  # a limit order has no slippage

    def _track(self, t: int, j: int, *, from_open: bool) -> None:
        """Update the watermark and excursions with bar t, after its stops were checked."""
        trade = self.trade[j]
        if trade is None:
            return
        d, entry = trade.direction, trade.avg_entry
        if self.p.close_only[j] or not from_open:
            best = worst = self.c[t][j]
        else:
            best, worst = (self.h[t][j], self.l[t][j]) if d > 0 else (self.l[t][j], self.h[t][j])
        if d * best > d * self.watermark[j]:
            self.watermark[j] = best
        trade.mfe = max(trade.mfe, d * (best / entry - 1))
        trade.mae = min(trade.mae, d * (worst / entry - 1))

    # -- decisions -------------------------------------------------------------------------------

    def _notional(self, j: int, t: int, target: float, equity: float) -> float | None:
        """Signed value wanted for asset j, or None when it cannot be sized yet."""
        s, value = self.sizing, self.sizing.value
        if s.method == "percent_equity":
            return target * value * equity
        if s.method == "fixed_notional":
            return target * value
        if s.method == "fixed_units":
            return target * value * self.c[t][j]
        if s.method == "risk_per_trade":
            assert self.risk.stop_loss is not None
            return target * value * equity / self.risk.stop_loss
        assert self.vol is not None
        vol = self.vol[t][j]
        if vol != vol or vol <= 0:
            return None
        return target * equity * min(value / vol, s.max_leverage)

    def _decide(self, t: int, equity: float) -> None:
        wanted: dict[int, tuple[float, str]] = {}
        for j in range(self.n):
            price = self.c[t][j]
            if price != price:
                continue
            target = self.tg[t][j]
            trade = self.trade[j]
            if (
                self.risk.max_holding_bars
                and trade
                and t - trade.entry_bar >= self.risk.max_holding_bars
            ):
                self.locked[j] = trade.direction
                self.acted[j] = 0.0
                wanted[j] = (0.0, "max_holding")
                continue
            if self.risk.has_price_exits and trade and self.p.close_only[j]:
                stop, goal, reason = self._levels(j)
                d = trade.direction
                if d * price <= d * stop or d * price >= d * goal:
                    # Only the close is known, so the exit is a new order for the next bar.
                    self.locked[j] = d
                    self.acted[j] = 0.0
                    wanted[j] = (0.0, reason if d * price <= d * stop else "take_profit")
                    continue
            if target != target:
                continue
            if self.locked[j]:
                if target * self.locked[j] > 0:
                    continue  # wait for a fresh signal after a risk exit
                self.locked[j] = 0
                self.acted[j] = 0.0 if self.qty[j] == 0 else self.acted[j]
            self.since[j] += 1
            changed = target != self.acted[j]
            due = (
                self.sizing.rebalance_every is not None
                and self.since[j] >= self.sizing.rebalance_every
            )
            if not changed and not due:
                continue
            notional = self._notional(j, t, target, equity)
            if notional is None:
                continue
            cap = self.risk.max_position_weight
            if cap is not None and abs(notional) > cap * equity:
                notional = math.copysign(cap * equity, notional)
            current = self.qty[j] * price / equity
            if not changed and abs(notional / equity - current) <= self.sizing.rebalance_tolerance:
                self.since[j] = 0
                continue
            self.acted[j], self.since[j] = target, 0
            wanted[j] = (notional, "signal" if changed else "rebalance")
        if not wanted:
            return
        # Scale the new positions together if they would exceed the leverage limit at these prices.
        fixed = sum(
            abs(q) * p
            for j, (q, p) in enumerate(zip(self.qty, self.last, strict=True))
            if q and j not in wanted
        )
        total = sum(abs(v) for v, _ in wanted.values())
        room = max(self.sizing.max_leverage * equity - fixed, 0.0)
        scale = min(1.0, room / total) if total > 0 else 1.0
        for j, (notional, reason) in wanted.items():
            units = notional * scale / self.c[t][j]
            if self.sizing.integer_units:
                units = math.trunc(units + math.copysign(1e-9, units))
            if abs(units - self.qty[j]) * self.c[t][j] < 1e-9:
                continue
            self._submit(j, t, units, reason)

    # -- main loop -------------------------------------------------------------------------------

    def run(self) -> EngineResult:
        total, n = self.p.shape
        t0 = self.start
        size = total - t0
        equity = np.full(size, self.capital)
        cash = np.full(size, self.capital)
        quantity = np.zeros((size, n))
        weights = np.zeros((size, n))
        commission, slippage = np.zeros(size), np.zeros(size)
        financing, turnover = np.zeros(size), np.zeros(size)
        peak = self.capital
        halted: int | None = None
        ruined = False
        ppy = self.p.ppy
        has_financing = bool(
            self.costs.cash_rate or self.costs.margin_rate or self.costs.borrow_rate
        )
        intrabar = self.risk.has_price_exits

        for t in range(t0, total):
            k = t - t0
            self.bar_commission = self.bar_slippage = self.bar_traded = 0.0
            if has_financing and k:
                short_value = sum(-q * p for q, p in zip(self.qty, self.last, strict=True) if q < 0)
                idle = (
                    self.cash - short_value
                )  # short-sale proceeds are collateral and earn nothing
                rate = idle * self.costs.cash_rate if idle > 0 else 0.0
                if self.cash < 0:
                    rate = self.cash * self.costs.margin_rate
                accrued = (rate - short_value * self.costs.borrow_rate) / ppy
                self.cash += accrued
                financing[k] = accrued

            before = [bool(q) for q in self.qty]
            if self.execution is Execution.NEXT_OPEN and k:
                self._fill_pending(t, self.o[t])

            for j in range(n):
                if self.qty[j] and not self.p.close_only[j] and self.c[t][j] == self.c[t][j]:
                    if intrabar:
                        self._check_intrabar(t, j, opened_now=not before[j])
                    if self.qty[j]:
                        self._track(t, j, from_open=True)

            if self.execution is Execution.NEXT_CLOSE and k:
                self._fill_pending(t, self.c[t])

            for j in range(n):
                if self.c[t][j] == self.c[t][j]:
                    self.last[j] = self.c[t][j]
                    if self.qty[j] and self.p.close_only[j]:
                        self._track(t, j, from_open=False)

            value = self._equity()
            if value <= 0 and not ruined:
                ruined = True
                self.events.append({"bar": t, "type": "ruin"})
                for j in range(n):
                    if self.qty[j]:
                        self._book(-1, j, t, -self.qty[j], self.last[j], "ruin", slip=False)
                self.pending = [None] * n
                value = 0.0
                self.cash = 0.0
            if not ruined:
                peak = max(peak, value)
                limit = self.risk.max_drawdown
                if halted is None and limit is not None and value / peak - 1 <= -limit:
                    halted = t
                    self.events.append(
                        {"bar": t, "type": "max_drawdown_halt", "drawdown": value / peak - 1}
                    )
                    for j in range(n):
                        if self.qty[j] or self.pending[j]:
                            self._submit(j, t, 0.0, "max_drawdown")
                if halted is None:
                    self._decide(t, value)
                if self.execution is Execution.SAME_CLOSE:
                    self._fill_pending(t, self.c[t])
                    value = self._equity()

            equity[k], cash[k] = value, self.cash
            if value > 0:
                for j in range(n):
                    if self.qty[j]:
                        quantity[k, j] = self.qty[j]
                        weights[k, j] = self.qty[j] * self.last[j] / value
                turnover[k] = self.bar_traded / value
            commission[k], slippage[k] = self.bar_commission, self.bar_slippage

        for order in self.pending:
            if order is not None:
                order.status, order.note = "expired", "the data ended before it could be filled"
        return EngineResult(
            index=self.p.index[t0:],
            symbols=self.p.symbols,
            equity=equity,
            cash=cash,
            quantity=quantity,
            weights=weights,
            commission=commission,
            slippage=slippage,
            financing=financing,
            turnover=turnover,
            orders=self.orders,
            fills=self.fills,
            trades=self.trades,
            open_trades=[x for x in self.trade if x is not None],
            events=self.events,
            ambiguous_bars=self.ambiguous,
            ruined=ruined,
            halted_bar=halted,
        )
