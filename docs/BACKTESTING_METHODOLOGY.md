# Backtesting methodology

A backtest is a calculation under assumptions. This document lists them. The code is in
`src/qrp/backtest/engine.py`, about 620 lines with no backtesting framework underneath.

## The timeline of a bar

| Order | What happens during bar *t* |
| --- | --- |
| 1 | Interest accrues on balances held since the previous close |
| 2 | Orders decided at the close of *t − 1* fill at the open of *t* (`next_open`) |
| 3 | Stops and targets are compared with the high and low of *t* |
| 4 | Orders decided at the close of *t − 1* fill at the close of *t* (`next_close`) |
| 5 | The portfolio is valued at the close of *t* |
| 6 | The strategy may use everything up to that close to decide an order for *t + 1* |

A signal never fills on the bar that produced it, with one exception. `same_close` assumes that the
close is known before it happens; it has to be enabled explicitly with `allow_same_close` and every
result carries a warning.

`next_open` is the default. For series with one price per day, such as reference exchange rates, the
engine refuses it and `next_close` has to be used.

Signals, orders and fills are three separate records. Any trade in the interface or in the Excel report
can be traced back to the bar that caused it.

## Order size and fills

The size of an order is fixed with the information available when it is sent: equity and price at the
close of the signal bar. When it fills, the number of units does not change unless the leverage limit
would be exceeded, in which case the order is reduced and recorded as *clipped*. With full investment
this happens whenever the price rises between the signal and the fill. When it falls, a small amount of
cash remains uninvested. Both effects exist in practice.

Sizing methods: share of equity, fixed amount, fixed units, volatility target, and risk per trade
(which needs a stop loss). By default a position is only changed when the target changes.
`rebalance_every` restores the target weight at a fixed interval.

With several assets, capital is divided equally between them and each one follows its own signal.

## Costs

- **Commission**: basis points of the traded value, plus a fixed amount, with an optional minimum.
- **Slippage**: an adverse move in basis points against the reference price. It is constant. There is
  no market impact, no partial fill for lack of volume and no dependence on volatility.
- **Financing**: annual rates for idle cash, borrowed cash and borrowed assets, all zero by default.

*Gross return* adds the paid costs back to the final equity. It is not a second run without costs,
because position sizes would then be different.

## Stops and targets

Stop loss, take profit, trailing stop, maximum holding period, maximum weight, and a maximum drawdown
that closes everything and stops trading.

- A gap through the stop fills at the open, not at the stop price.
- A stop pays slippage. A target is a limit order and does not.
- If a bar touches both, the order of events is unknown. The `pessimistic` default takes the stop. The
  number of such bars is reported.
- The trailing level uses prices up to the previous bar.
- With one price per bar, the condition is checked at the close and the exit fills on the next bar.
- After a stop, the strategy waits for a new signal before entering in the same direction.

## Benchmark

Every result is compared with buying and holding the same assets over the same dates, with the same
costs and execution. The strategy starts on the chosen date even if its indicators need a warm-up, and
stays in cash meanwhile. Earlier data, when available, is used for the warm-up.

## Validation

| Question | Tool |
| --- | --- |
| Does the strategy use future data? | **Look-ahead audit**. Signals are recalculated with the future removed and with the future replaced by noise. Any change in the past is a leak. |
| Do the parameters work on data they have not seen? | **Holdout**. Parameters are chosen before a date and evaluated after it. |
| Would choosing them regularly have worked? | **Walk-forward**. Parameters are chosen in each window and traded in the next one. The joined out-of-sample segments form a single run with real transitions between parameter sets. |
| Is the best result a product of trying many? | **Deflated Sharpe ratio** and **probability of backtest overfitting** (combinatorially symmetric cross-validation). |
| Is the parameter choice fragile? | **Sensitivity map** of the whole grid, always shown next to the best value. |
| Does it survive worse conditions? | Costs multiplied up to ten times, delays of up to five bars, noise added to the prices. |
| Is the timing better than luck? | **Random timing**. Strategies with the same exposure and average holding period, but random entry dates. |
| Is it better than the benchmark? | **Paired block bootstrap** of the difference between Sharpe ratios, which keeps autocorrelation and the link between both series. |

Passing the audit is strong evidence and not proof: a leak that only shows at untested dates would not
be found. Neither the deflated Sharpe ratio nor the probability of overfitting knows how many ideas were
tried outside the grid.

## How the engine is checked

- A second, vectorised implementation that exists only in the tests agrees with the engine on random
  price paths, signals and costs.
- Property-based tests check that cash, positions and costs always reconcile with equity, that a
  position never exceeds the leverage limit when an order fills, and that changing future prices never
  changes past results.
- Small cases calculated by hand cover gaps, stops, reversals, minimum commissions and borrowing.
- `scripts/verify_demo.py` recalculates the published EUR/USD study from the source CSV in plain Python,
  without importing the engine for its own figures. Both agree to more than ten decimals. The comparison
  is part of the test suite.

## What it does not model

Order book, market impact, liquidity limits, partial fills, taxes, dividends paid as cash, margin calls
by a broker, trading calendars and delistings. A result from daily bars should not be used to judge a
strategy whose edge is smaller than the uncertainty in these items.
