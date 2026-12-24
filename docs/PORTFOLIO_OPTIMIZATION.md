# Portfolio optimisation

The code is in `src/qrp/portfolio`. Portfolio Lab answers two different questions, and keeps them apart:

- **Analysis** estimates returns and covariance over the whole selected period and shows what each method
  would choose. It uses data from the entire period, so it is a description and never evidence. The
  interface labels it *Used to estimate*.
- **Walk-forward simulation** re-estimates everything at each rebalance with earlier returns only, and
  trades the weights through the backtesting engine with costs. This is the comparison that counts.

## Methods

| Method | Problem | Uses expected returns |
| --- | --- | --- |
| Equal weight | *w = 1/n* | No |
| Minimum variance | min *w'Σw* | No |
| Risk parity | Equal risk contributions, long only | No |
| Maximum Sharpe | max *(μ − r_f)'w / √(w'Σw)* | Yes |
| Mean-variance | max *μ'w − (λ/2) w'Σw* | Yes |

Weights add up to one. Limits apply to each asset and can allow short positions, except in risk parity,
which ignores them by construction. The maximum Sharpe portfolio does not exist when no allowed
combination is expected to beat the risk-free rate. The platform says so instead of returning a corner
solution, and in a simulation it keeps the previous weights and reports how many times this happened.

**Solvers.** Quadratic problems use SLSQP. The result is accepted only if it satisfies the first-order
conditions within a tolerance, so a solver that stops early causes an error and not a wrong portfolio.
Maximum Sharpe is found along the efficient frontier. Risk parity uses cyclical coordinate descent
(Griveau-Billion, Richard and Roncalli, 2013). The tests compare them with closed-form solutions and
with a dense grid of portfolios.

## Estimates

| | Options | Default |
| --- | --- | --- |
| Covariance | Sample, Ledoit–Wolf shrinkage, exponentially weighted (0.94) | Ledoit–Wolf |
| Expected returns | Historical mean, Bayes–Stein shrinkage (Jorion, 1986), equal | Historical mean |

Returns are calculated on the dates that all the assets share. Prices are never carried forward, since
that creates zero returns that lower the correlation artificially.

## Uncertainty of the weights

Average returns are estimated very badly. With 20 % volatility and ten years of data, the standard error
of an annual mean is 6.3 percentage points, often more than the difference between assets. Optimisers
that use them amplify that error.

*How stable are the weights?* repeats the estimation and the optimisation on block-bootstrapped versions
of the same history and shows the range of weights for every asset. If a method moves from 0 % to 80 %
depending on the sample, its exact answer means little.

## An example with real data

Eight currencies held by a euro investor, ECB reference rates, monthly rebalancing, 512 observations of
history, 2001 to 2026, default costs:

![Portfolio simulation](assets/screenshots/portfolio.png)

Maximum Sharpe, the method that uses expected returns, finished last, below equal weight and below doing
nothing. Interest on the currencies is not in the data, so the figures are not what an investor would
have earned.

## Limits

- Costs are charged in the simulation but the optimiser does not take them into account.
- One period ahead. No turnover penalty, no views (Black–Litterman), no sector limits.
- Variance treats gains and losses alike and assumes that covariances are stable enough to be useful.
