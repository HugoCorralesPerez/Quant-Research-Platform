"""Backtesting engine: hand-worked ledgers, an independent reference and temporal properties."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from qrp.backtest.config import Costs, Execution, RiskRules, Sizing
from qrp.backtest.engine import Engine, EngineResult
from qrp.backtest.runner import build_panel
from qrp.core.errors import ConfigError
from qrp.core.types import Bars
from tests.conftest import make_bars, random_bars

FREE = Costs(commission_bps=0, slippage_bps=0)


def run(
    bars: Bars | list[Bars],
    targets,
    *,
    capital: float = 1000.0,
    execution: Execution = Execution.NEXT_OPEN,
    costs: Costs = FREE,
    sizing: Sizing | None = None,
    risk: RiskRules | None = None,
    start: int = 0,
) -> EngineResult:
    group = bars if isinstance(bars, list) else [bars]
    panel = build_panel(group)
    array = np.asarray(targets, dtype=float).reshape(panel.shape[0], len(group))
    return Engine(
        panel,
        array,
        capital=capital,
        execution=execution,
        costs=costs,
        sizing=sizing or Sizing(),
        risk=risk or RiskRules(),
        start=start,
    ).run()


def check_identity(res: EngineResult, closes: np.ndarray, capital: float) -> None:
    """Final equity = capital + closed trades + open trades at market + financing."""
    open_pnl = 0.0
    for t in res.open_trades:
        held = res.quantity[-1, t.asset]
        open_pnl += (
            held * closes[t.asset]
            - t.direction * (t.entry_value - t.exit_value)
            - t.commission
            - t.slippage
        )
    expected = capital + sum(t.net_pnl for t in res.trades) + open_pnl + res.financing.sum()
    assert res.equity[-1] == pytest.approx(expected, abs=1e-6)


class TestExecutionTiming:
    bars = make_bars([10, 10, 20, 20, 25], open_=[10, 10, 12, 18, 24])

    def test_next_open_ledger(self) -> None:
        res = run(self.bars, [1, 1, 0, 0, 0])
        # Signal at close 0: 1000/10 = 100 units. Filled at open 1. Exit decided at close 2, filled at open 3.
        assert [(f.bar, f.qty, f.price) for f in res.fills] == [(1, 100, 10), (3, -100, 18)]
        assert res.equity.tolist() == [1000, 1000, 2000, 1800, 1800]
        assert [(o.signal_bar, o.fill_bar) for o in res.orders] == [(0, 1), (2, 3)]

    def test_next_close_ledger(self) -> None:
        res = run(self.bars, [1, 1, 0, 0, 0], execution=Execution.NEXT_CLOSE)
        assert [(f.bar, f.price) for f in res.fills] == [(1, 10), (3, 20)]
        assert res.equity.tolist() == [1000, 1000, 2000, 2000, 2000]

    def test_same_close_ledger(self) -> None:
        res = run(self.bars, [0, 1, 0, 0, 0], execution=Execution.SAME_CLOSE)
        assert [(f.bar, f.price) for f in res.fills] == [(1, 10), (2, 20)]

    def test_a_signal_on_the_last_bar_is_never_filled(self) -> None:
        res = run(self.bars, [0, 0, 0, 0, 1])
        assert res.fills == []
        assert res.orders[0].status == "expired"
        assert res.equity[-1] == 1000

    def test_no_fill_happens_on_the_signal_bar(self) -> None:
        rng = np.random.default_rng(1)
        res = run(random_bars(300), rng.integers(-1, 2, 300))
        assert res.fills
        assert all(o.fill_bar == o.signal_bar + 1 for o in res.orders if o.fill_bar is not None)

    def test_an_oracle_of_the_current_bar_gains_nothing(self) -> None:
        """Knowing whether bar t rose must be worthless for prices that are independent over time."""
        rng = np.random.default_rng(7)
        n = 4000
        body = rng.normal(0, 0.01, n)
        close = 100 * np.exp(np.cumsum(body))
        bars = make_bars(close, open_=close / np.exp(body))  # no overnight gap
        oracle = np.sign(body).clip(0)
        honest = np.diff(np.log(run(bars, oracle).equity))
        cheating = np.diff(np.log(run(bars, np.roll(oracle, -1)).equity))
        assert abs(honest.mean()) < 4 * honest.std() / np.sqrt(n)
        assert cheating.mean() > 20 * cheating.std() / np.sqrt(n)

    def test_next_open_is_refused_on_close_only_data(self) -> None:
        bars = make_bars([1, 2, 3], close_only=True)
        with pytest.raises(ConfigError, match="next_close"):
            run(bars, [1, 1, 1])
        assert run(bars, [1, 1, 1], execution=Execution.NEXT_CLOSE).fills[0].price == 2


class TestCosts:
    def test_round_trip_by_hand(self) -> None:
        # 1 % commission and 1 % slippage. Buy at 10.1; units = 1000 / (10.1 * 1.01). Sell at 19.8.
        bars = make_bars([10, 10, 20, 20], open_=[10, 10, 10, 20])
        res = run(bars, [1, 1, 0, 0], costs=Costs(commission_bps=100, slippage_bps=100))
        units = 1000 / (10.1 * 1.01)
        assert res.fills[0].qty == pytest.approx(units)
        assert res.fills[0].commission == pytest.approx(units * 10.1 * 0.01)
        assert res.fills[0].slippage == pytest.approx(units * 0.1)
        assert res.cash[1] == pytest.approx(0, abs=1e-9)
        assert res.equity[-1] == pytest.approx(units * 19.8 * 0.99)
        trade = res.trades[0]
        assert trade.gross_pnl == pytest.approx(units * 10)
        assert trade.net_pnl == pytest.approx(res.equity[-1] - 1000)

    def test_fixed_and_minimum_commission(self) -> None:
        bars = make_bars([10, 10, 10, 10])
        sizing = Sizing(method="fixed_units", value=10)
        res = run(
            bars,
            [1, 1, 0, 0],
            sizing=sizing,
            costs=Costs(commission_bps=0, commission_fixed=2, slippage_bps=0),
        )
        assert res.equity[-1] == pytest.approx(996)
        res = run(
            bars,
            [1, 1, 0, 0],
            sizing=sizing,
            costs=Costs(commission_bps=10, commission_min=5, slippage_bps=0),
        )
        assert res.equity[-1] == pytest.approx(990)

    def test_cash_never_goes_negative_without_leverage(self) -> None:
        rng = np.random.default_rng(3)
        costs = Costs(commission_bps=20, commission_fixed=1, commission_min=3, slippage_bps=15)
        res = run(random_bars(500, vol=0.04), rng.integers(0, 2, 500), costs=costs)
        assert res.cash.min() >= -1e-9

    def test_higher_costs_never_help(self) -> None:
        rng = np.random.default_rng(4)
        signal, bars = rng.integers(0, 2, 400), random_bars(400)
        finals = [
            run(bars, signal, costs=Costs(commission_bps=c, slippage_bps=c)).equity[-1]
            for c in (0, 1, 5, 20)
        ]
        assert finals == sorted(finals, reverse=True)

    def test_financing(self) -> None:
        bars = make_bars([10] * 4, ppy=365)
        res = run(
            bars, [0, 0, 0, 0], costs=Costs(commission_bps=0, slippage_bps=0, cash_rate=0.365)
        )
        assert res.equity[-1] == pytest.approx(1000 * 1.001**3)
        # Short 100 units at 10 with a 36.5 % borrow rate: 1 per bar on the two bars held overnight.
        res = run(
            bars, [-1, -1, -1, -1], costs=Costs(commission_bps=0, slippage_bps=0, borrow_rate=0.365)
        )
        assert res.financing.tolist() == pytest.approx([0, 0, -1, -1])


class TestShortsAndReversals:
    def test_short_by_hand(self) -> None:
        bars = make_bars([10, 10, 8, 8], open_=[10, 10, 9, 8])
        res = run(bars, [-1, -1, 0, 0])
        assert res.equity.tolist() == [1000, 1000, 1200, 1200]
        assert res.trades[0].direction == -1
        assert res.trades[0].net_pnl == 200

    def test_reversal_closes_one_trade_and_opens_another(self) -> None:
        bars = make_bars([10, 10, 20, 20, 10], open_=[10, 10, 10, 20, 20])
        res = run(bars, [1, 1, -1, -1, -1])
        assert len(res.fills) == 2
        assert res.fills[1].qty == pytest.approx(-200)  # sells 100 held and 100 more
        assert res.trades[0].net_pnl == 1000
        assert res.open_trades[0].direction == -1
        assert res.equity[-1] == pytest.approx(2000 + 100 * 10)

    def test_ruin_stops_the_account_at_zero(self) -> None:
        bars = make_bars([10, 10, 25, 30], open_=[10, 10, 10, 25])
        res = run(bars, [-1] * 4)
        assert res.ruined
        assert res.equity[2:].tolist() == [0, 0]


class TestStops:
    def test_stop_fills_at_its_level(self) -> None:
        bars = make_bars(
            [100, 100, 95], open_=[100, 100, 99], high=[100, 101, 99], low=[100, 98, 85]
        )
        res = run(bars, [1, 1, 1], risk=RiskRules(stop_loss=0.10))
        assert (res.fills[1].bar, res.fills[1].price) == (2, 90)
        assert res.trades[0].exit_reason == "stop_loss"

    def test_gap_fills_at_the_open(self) -> None:
        bars = make_bars(
            [100, 100, 80], open_=[100, 100, 82], high=[100, 100, 83], low=[100, 98, 79]
        )
        res = run(bars, [1, 1, 1], risk=RiskRules(stop_loss=0.10))
        assert res.fills[1].price == 82

    def test_stop_can_trigger_on_the_entry_bar(self) -> None:
        bars = make_bars(
            [100, 95, 95], open_=[100, 100, 95], high=[100, 100, 95], low=[100, 85, 95]
        )
        res = run(bars, [1, 1, 1], risk=RiskRules(stop_loss=0.10))
        assert (res.trades[0].entry_bar, res.trades[0].exit_bar) == (1, 1)

    def test_a_position_opened_at_the_close_is_not_stopped_by_that_bar(self) -> None:
        bars = make_bars(
            [100, 100, 100], open_=[100, 100, 100], high=[100, 100, 100], low=[100, 50, 100]
        )
        res = run(bars, [1, 1, 1], execution=Execution.NEXT_CLOSE, risk=RiskRules(stop_loss=0.10))
        assert res.trades == []

    @pytest.mark.parametrize(("policy", "price"), [("pessimistic", 90), ("optimistic", 110)])
    def test_ambiguous_bar_follows_the_policy_and_is_counted(
        self, policy: str, price: float
    ) -> None:
        bars = make_bars(
            [100, 100, 100], open_=[100, 100, 100], high=[100, 101, 115], low=[100, 99, 85]
        )
        res = run(
            bars,
            [1, 1, 1],
            risk=RiskRules(stop_loss=0.10, take_profit=0.10, intrabar_policy=policy),
        )
        assert res.fills[1].price == pytest.approx(price)
        assert res.ambiguous_bars == 1

    def test_take_profit_is_a_limit_order_without_slippage(self) -> None:
        bars = make_bars(
            [100, 100, 105], open_=[100, 100, 101], high=[100, 100, 112], low=[100, 100, 100]
        )
        res = run(
            bars,
            [1, 1, 1],
            risk=RiskRules(take_profit=0.10),
            costs=Costs(commission_bps=0, slippage_bps=50),
        )
        assert res.fills[1].price == pytest.approx(110)
        assert res.fills[1].slippage == 0

    def test_trailing_stop_uses_the_high_of_previous_bars_only(self) -> None:
        # Bar 2 makes a new high of 130 and falls to 118 in the same bar. The order of both is unknown,
        # so the 10 % trail still hangs from the previous high (105) and the stop waits until bar 3.
        bars = make_bars(
            [100, 104, 120, 110],
            open_=[100, 100, 105, 119],
            high=[100, 105, 130, 119],
            low=[100, 100, 104, 108],
        )
        res = run(bars, [1, 1, 1, 1], risk=RiskRules(trailing_stop=0.10))
        assert res.fills[1].bar == 3
        assert res.fills[1].price == pytest.approx(117)
        assert res.trades[0].exit_reason == "trailing_stop"

    def test_short_stop_is_mirrored(self) -> None:
        bars = make_bars(
            [100, 100, 105], open_=[100, 100, 101], high=[100, 100, 112], low=[100, 100, 100]
        )
        res = run(bars, [-1, -1, -1], risk=RiskRules(stop_loss=0.10))
        assert res.fills[1].price == pytest.approx(110)

    def test_no_reentry_until_the_signal_resets(self) -> None:
        close = [100, 100, 85, 85, 85, 85, 85]
        bars = make_bars(close, open_=[100, 100, 100, 85, 85, 85, 85])
        res = run(bars, [1, 1, 1, 1, 0, 1, 1], risk=RiskRules(stop_loss=0.10))
        assert [f.bar for f in res.fills] == [1, 2, 6]

    def test_close_only_stop_becomes_an_order_for_the_next_bar(self) -> None:
        bars = make_bars([100, 100, 85, 70, 70], close_only=True)
        res = run(bars, [1] * 5, execution=Execution.NEXT_CLOSE, risk=RiskRules(stop_loss=0.10))
        # The breach is seen at 85 and filled at 70: the loss is larger than the stop level.
        assert (res.fills[1].bar, res.fills[1].price) == (3, 70)
        assert res.trades[0].exit_reason == "stop_loss"

    def test_max_holding(self) -> None:
        res = run(random_bars(30), [1] * 30, risk=RiskRules(max_holding_bars=5))
        assert (
            res.trades[0].exit_bar - res.trades[0].entry_bar == 6
        )  # decided after 5 bars, filled next bar
        assert len(res.trades) == 1

    def test_drawdown_limit_liquidates_and_halts(self) -> None:
        bars = make_bars([100, 100, 70, 60, 200, 200], open_=[100, 100, 100, 70, 60, 200])
        res = run(bars, [1, 1, 1, 0, 1, 1], risk=RiskRules(max_drawdown=0.25))
        assert res.halted_bar == 2
        assert [f.bar for f in res.fills] == [1, 3]
        assert res.equity[-1] == 700


class TestSizing:
    bars = make_bars([100, 100, 100, 100])

    def test_methods(self) -> None:
        def units(**kwargs) -> float:
            risk = kwargs.pop("risk", None)
            return run(self.bars, [1] * 4, sizing=Sizing(**kwargs), risk=risk).fills[0].qty

        assert units(value=0.5) == 5
        assert units(method="fixed_notional", value=300) == 3
        assert units(method="fixed_units", value=2) == 2
        assert units(
            method="risk_per_trade", value=0.02, risk=RiskRules(stop_loss=0.05)
        ) == pytest.approx(4)
        assert units(value=0.5, risk=RiskRules(max_position_weight=0.2)) == pytest.approx(2)

    def test_integer_units(self) -> None:
        bars = make_bars([300, 300, 300])
        assert run(bars, [1] * 3, sizing=Sizing(integer_units=True)).fills[0].qty == 3

    def test_volatility_target_uses_past_returns_only(self) -> None:
        bars = random_bars(200, vol=0.02)
        sizing = Sizing(method="volatility_target", value=0.10, vol_window=20, max_leverage=3)
        res = run(bars, [1] * 200, sizing=sizing)
        first = res.orders[0]
        r = np.log(bars.close).diff()
        vol = r.iloc[first.signal_bar - 19 : first.signal_bar + 1].std() * np.sqrt(365)
        assert first.signal_bar == 20
        assert first.target_qty == pytest.approx(0.10 / vol * 1000 / bars.close.iloc[20])

    def test_leverage_limit(self) -> None:
        res = run(self.bars, [1] * 4, sizing=Sizing(value=2, max_leverage=2))
        assert res.fills[0].qty == 20
        assert res.gross_exposure[-1] == pytest.approx(2)

    def test_periodic_rebalance_restores_the_weight(self) -> None:
        bars = make_bars([100, 100, 200, 200, 200])
        res = run(bars, [1] * 5, sizing=Sizing(value=0.5, rebalance_every=1))
        assert res.weights[-1, 0] == pytest.approx(0.5)
        assert run(bars, [1] * 5, sizing=Sizing(value=0.5)).weights[-1, 0] == pytest.approx(
            1000 / 1500
        )


class TestMultipleAssets:
    def test_weights_and_cash(self) -> None:
        a, b = make_bars([10, 10, 20], symbol="A"), make_bars([50, 50, 50], symbol="B")
        res = run([a, b], [[0.5, 0.25]] * 3)
        assert res.quantity[1].tolist() == [50, 5]
        assert res.equity.tolist() == [1000, 1000, 1500]
        assert res.cash[-1] == 250

    def test_sales_fund_purchases_on_the_same_bar(self) -> None:
        a, b = make_bars([10] * 4, symbol="A"), make_bars([10] * 4, symbol="B")
        res = run([a, b], [[1, 0], [0, 1], [0, 1], [0, 1]])
        assert res.quantity[-1].tolist() == [0, 100]

    def test_missing_bar_delays_the_order_and_keeps_the_last_valuation(self) -> None:
        a, b = (
            make_bars([10, 10, 10, 10, 10], symbol="A"),
            make_bars([20, 20, 30, 40, 50], symbol="B"),
        )
        b = b.with_frame(b.frame.drop(b.frame.index[[1, 3]]))
        res = run([a, b], [[0, 1]] * 5)
        assert (res.orders[0].signal_bar, res.orders[0].fill_bar) == (0, 2)
        assert res.fills[0].price == 30
        units = 1000 / 30  # sized for 50 units at 20, reduced by the capital available at 30
        assert res.fills[0].qty == pytest.approx(units)
        assert res.equity[3] == pytest.approx(units * 30)
        assert res.equity[4] == pytest.approx(units * 50)


def reference_long_only(
    o: np.ndarray, c: np.ndarray, signal: np.ndarray, capital: float, fee: float, slip: float
) -> np.ndarray:
    """Independent computation for long/flat, fully invested, next-open fills.

    It works trade by trade on whole segments instead of bar by bar, so it shares no logic with the
    engine: a mistake would have to be made twice, in two different ways, to go unnoticed.
    """
    n = len(c)
    equity = np.empty(n)
    held = np.concatenate([[False], signal[:-1] > 0])  # position during bar t was decided at t-1
    edges = np.flatnonzero(np.diff(np.concatenate([[0], held.astype(int), [0]])))
    cash, cursor = capital, 0
    for a, b in zip(edges[::2], edges[1::2], strict=True):
        equity[cursor:a] = cash
        units = min(cash / c[a - 1], cash / (o[a] * (1 + slip) * (1 + fee)))
        cash -= units * o[a] * (1 + slip) * (1 + fee)
        equity[a:b] = cash + units * c[a:b]
        if b < n:
            cash += units * o[b] * (1 - slip) * (1 - fee)
        cursor = b
    if cursor < n:
        equity[cursor:] = cash
    return equity


@settings(max_examples=150, deadline=None)
@given(
    seed=st.integers(0, 10**6),
    n=st.integers(5, 200),
    fee=st.floats(0, 100),
    slip=st.floats(0, 100),
    switch=st.floats(0.02, 0.9),
)
def test_engine_matches_the_independent_reference(
    seed: int, n: int, fee: float, slip: float, switch: float
) -> None:
    rng = np.random.default_rng(seed)
    bars = random_bars(n, seed=seed, vol=0.03)
    signal = (np.cumsum(rng.random(n) < switch) % 2).astype(float)
    res = run(bars, signal, costs=Costs(commission_bps=fee, slippage_bps=slip), capital=50_000)
    expected = reference_long_only(
        bars.frame["open"].to_numpy(), bars.close.to_numpy(), signal, 50_000, fee / 1e4, slip / 1e4
    )
    np.testing.assert_allclose(res.equity, expected, rtol=1e-10)


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 10**6), assets=st.integers(1, 4), shorts=st.booleans())
def test_accounting_identity_under_every_feature(seed: int, assets: int, shorts: bool) -> None:
    """Equity must equal capital plus every recorded gain and cost, whatever rules are active."""
    rng = np.random.default_rng(seed)
    group = [random_bars(150, seed=seed + i, vol=0.03, symbol=f"A{i}") for i in range(assets)]
    targets = rng.choice([-1, 0, 1] if shorts else [0, 0.5, 1], size=(150, assets)) / assets
    targets = np.where(rng.random(targets.shape) < 0.7, np.nan, targets)
    risk = RiskRules(
        stop_loss=float(rng.uniform(0.02, 0.2)),
        take_profit=float(rng.uniform(0.02, 0.3)),
        trailing_stop=float(rng.uniform(0.02, 0.2)),
        max_holding_bars=int(rng.integers(3, 60)),
    )
    costs = Costs(
        commission_bps=5,
        commission_fixed=0.5,
        commission_min=1,
        slippage_bps=8,
        cash_rate=0.02,
        margin_rate=0.05,
        borrow_rate=0.03,
    )
    sizing = Sizing(max_leverage=float(rng.uniform(1, 2)), rebalance_every=int(rng.integers(1, 30)))
    res = run(group, targets, costs=costs, risk=risk, sizing=sizing, capital=10_000)
    if not res.ruined:
        check_identity(res, np.array([b.close.iloc[-1] for b in group]), 10_000)
    assert res.commission.sum() == pytest.approx(sum(f.commission for f in res.fills))
    assert res.slippage.sum() == pytest.approx(sum(f.slippage for f in res.fills))


@pytest.mark.parametrize("execution", list(Execution))
def test_the_past_does_not_depend_on_the_future(execution: Execution) -> None:
    """Cutting the data at bar k must leave every equity value before k unchanged."""
    rng = np.random.default_rng(11)
    bars = random_bars(300, vol=0.03)
    signal = np.repeat(rng.integers(-1, 2, 60), 5).astype(float)
    kwargs = {
        "execution": execution,
        "costs": Costs(commission_bps=5, slippage_bps=5),
        "risk": RiskRules(stop_loss=0.05, take_profit=0.08, trailing_stop=0.06),
        "sizing": Sizing(method="volatility_target", value=0.3, max_leverage=2, rebalance_every=5),
    }
    full = run(bars, signal, **kwargs)
    for cut in (60, 151, 299):
        part = run(bars.head(cut), signal[:cut], **kwargs)
        np.testing.assert_array_equal(part.equity, full.equity[:cut])


def test_long_only_portfolio_never_borrows() -> None:
    """Unrounded: weights that add up to 1 are funded after costs, on every rebalance."""
    rng = np.random.default_rng(5)
    group = [random_bars(400, seed=i, vol=0.03, symbol=str(i)) for i in range(4)]
    targets = np.full((400, 4), np.nan)
    targets[::7] = rng.dirichlet(np.ones(4), size=len(targets[::7]))
    res = run(
        group,
        targets,
        costs=Costs(commission_bps=10, slippage_bps=10),
        sizing=Sizing(rebalance_every=1),
    )
    assert res.cash.min() > -1e-8
    assert res.gross_exposure.max() <= 1 + 1e-12


def test_start_position_ignores_earlier_bars() -> None:
    bars = random_bars(100)
    res = run(bars, np.ones(100), start=40)
    assert len(res.equity) == 60
    assert res.equity[0] == 1000
    assert res.fills[0].bar == 41


def test_integer_capital_does_not_truncate_equity() -> None:
    """Regression: an int capital used to create integer arrays and drop the decimals."""
    bars = random_bars(50)
    a, b = run(bars, np.ones(50), capital=1000), run(bars, np.ones(50), capital=1000.0)  # type: ignore[arg-type]
    np.testing.assert_array_equal(a.equity, b.equity)
    assert a.equity.dtype == float


def test_results_are_reproducible() -> None:
    bars, signal = random_bars(300), np.random.default_rng(0).integers(0, 2, 300)
    a, b = run(bars, signal), run(bars, signal)
    assert a.equity.tobytes() == b.equity.tobytes()


def test_union_calendar_of_assets_is_sorted_and_unique() -> None:
    a = random_bars(20)
    b = random_bars(20, seed=1)
    b = b.with_frame(b.frame.set_axis(b.frame.index + pd.Timedelta(days=5)))
    panel = build_panel([a, b])
    assert panel.index.is_monotonic_increasing
    assert panel.index.is_unique
    assert len(panel.index) == 25
