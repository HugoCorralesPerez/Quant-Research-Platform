# Risk management

Risk rules act in two places. **During a backtest**, stops, exposure limits and the maximum drawdown
change what the strategy does; they are described in
[BACKTESTING_METHODOLOGY.md](BACKTESTING_METHODOLOGY.md). **Risk Center** measures the risk of a set of
weights. Its code is in `src/qrp/risk`.

## What is measured

| Block | Content |
| --- | --- |
| Value at risk and expected shortfall | Historical, normal and Cornish–Fisher, at 95 % and 99 %, for one period |
| VaR backtest | Each return against the VaR estimated with the 250 before it, and Kupiec's test of the number of breaches |
| Risk contributions | Euler decomposition of volatility: the contributions add up to the total |
| Concentration | Herfindahl index of the weights and the equivalent number of positions |
| Stress | Volatility multiplied by 1.5 and 2, correlations moved half way to 1, and both |
| History | Worst loss over 1, 5, 21 and 63 bars holding the current weights |
| Scenario | Instant price moves that the user enters for each asset |

## How to read it

- VaR is a threshold and not a maximum loss. Expected shortfall is the average beyond it.
- Historical VaR at 99 % depends on the worst 1 % of the observations. When there are fewer than five
  of them, the table marks the figure as unreliable.
- Normal VaR understates losses in series with fat tails. The Cornish–Fisher correction only works with
  moderate skewness and kurtosis, and is left empty when it would not be a valid quantile (Maillard,
  2012).
- VaR is for one period. It is not multiplied by the square root of time, which assumes independent
  returns.
- The table of stresses assumes normal returns. The table of worst historical periods does not.

## Limits and alerts

The user sets limits for gross exposure, largest position, concentration, one-period VaR, drawdown and
volatility. An alert compares a measurement with them: amber from 80 % of the limit, red above it.

Limits describe what the user has decided to accept. The platform does not know anyone's situation or
objectives, does not suggest limits and does not suggest trades. The default values are starting points
for the form.

## What is not covered

Liquidity, credit and counterparty risk, options and other non-linear positions, currency exposure of
foreign assets, and dependence that only appears in crises beyond the correlation stress.
