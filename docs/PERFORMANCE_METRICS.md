# Performance metrics

All metrics come from `src/qrp/analytics/metrics.py`. The interface and the reports read the names,
formulas and notes below from the same definitions, and a test checks that this page matches them.

## Conventions

- *E* is equity at each close, net of costs. *r* is its simple return per bar: `r_t = E_t / E_{t−1} − 1`.
- *ppy* is the number of bars in a year. It is not assumed to be 252: it comes from the data and the type
  of asset. Exchange rates of the ECB have 256 observations a year, and cryptocurrencies 365.
- *r_f* is the risk-free rate per bar: `(1 + annual rate)^(1/ppy) − 1`. It is zero unless configured.
- Volatility is the sample standard deviation, with *T − 1*.
- A metric that cannot be calculated is empty, with the reason. It is never replaced by zero. Examples:
  the Sharpe ratio of a series without variation, or the profit factor without losing trades.
- Trades are counted from flat to flat. Open positions at the end are not closed artificially; they count
  in equity and not in trade statistics.

## Return

| Metric | Formula | Notes |
| --- | --- | --- |
| Total return | `E_T / E_0 − 1` | Net of costs. |
| Gross return | `(E_T + Σ commissions + Σ slippage) / E_0 − 1` | Adds back the costs paid by the same trades. It is not a re-run without costs, where position sizes would differ. |
| CAGR | `(E_T / E_0)^(1/Y) − 1,  Y = calendar days / 365.25` |  |
| Annualized return | `mean(r) · ppy` | Arithmetic. It exceeds the CAGR by about half the variance. |

## Risk

| Metric | Formula | Notes |
| --- | --- | --- |
| Volatility | `stdev(r) · √ppy,  sample stdev` |  |
| Downside deviation | `√(mean(min(r − r_f, 0)²)) · √ppy` | The mean runs over all periods, not only the negative ones. |
| Maximum drawdown | `min_t (E_t / max_{s≤t} E_s − 1)` |  |
| Longest drawdown | `longest run of bars below a previous peak` |  |
| VaR 95 % | `−quantile_{5 %}(r)` | One period, historical. A positive number is a loss. |
| CVaR 95 % | `−mean(r \| r ≤ −VaR_95)` | Average loss in the worst 5 % of periods. |
| VaR 99 % | `−quantile_{1 %}(r)` |  |
| CVaR 99 % | `−mean(r \| r ≤ −VaR_99)` |  |
| Skewness | `bias-corrected third standardised moment of r` |  |
| Excess kurtosis | `bias-corrected fourth standardised moment of r − 3` |  |

## Risk-adjusted

| Metric | Formula | Notes |
| --- | --- | --- |
| Sharpe ratio | `√ppy · mean(r − r_f) / stdev(r − r_f)` |  |
| Sharpe standard error | `√ppy · √((1 − γ₃·SR + (γ₄−1)/4·SR²)/(T−1)),  SR per period` | Accounts for skewness and fat tails, not for autocorrelation. |
| Probabilistic Sharpe | `Φ(SR / se(SR))` | Probability that the true Sharpe ratio is above zero (Bailey and López de Prado, 2012). Ignores how many variants were tried. |
| Sortino ratio | `mean(r − r_f) · ppy / downside deviation` |  |
| Calmar ratio | `CAGR / \|maximum drawdown\|` |  |
| Recovery factor | `(E_T − E_0) / max_t (peak_t − E_t)` | Both in currency. |

## Trades

| Metric | Formula | Notes |
| --- | --- | --- |
| Closed trades | `round trips from flat to flat` |  |
| Win rate | `trades with net profit > 0 / closed trades` |  |
| Average win | `mean net profit of winning trades` |  |
| Average loss | `mean net profit of losing trades` |  |
| Profit factor | `Σ net wins / \|Σ net losses\|` |  |
| Expectancy | `mean net profit per closed trade` |  |
| Average holding period | `mean(exit bar − entry bar)` |  |
| Maximum consecutive losses | `longest run of losing trades` |  |

## Activity and costs

| Metric | Formula | Notes |
| --- | --- | --- |
| Time in market | `share of bars with an open position` |  |
| Annual turnover | `Σ traded value / equity / years` |  |
| Commissions | `Σ commissions` |  |
| Slippage | `Σ \|fill − reference\| · units` |  |
| Cost drag | `gross return − total return` |  |

## Relative to the benchmark

| Metric | Formula | Notes |
| --- | --- | --- |
| Alpha | `ppy · intercept of (r − r_f) on (r_b − r_f)` |  |
| Beta | `cov(r, r_b) / var(r_b)` |  |
| Correlation with benchmark | `corr(r, r_b)` |  |
| Tracking error | `stdev(r − r_b) · √ppy` |  |
| Information ratio | `ppy · mean(r − r_b) / tracking error` |  |
| Excess CAGR | `CAGR − benchmark CAGR` |  |

## Statistical tests on results

**Deflated Sharpe ratio** (Bailey and López de Prado, 2014). The probability that the Sharpe ratio is
above the maximum expected from as many unskilled trials as combinations were tested, given the variance
between them. It treats the trials as independent. Neighbouring parameters are not, which makes the
correction conservative.

**Probability of backtest overfitting** (Bailey, Borwein, López de Prado and Zhu, 2017). The history is
divided into blocks. For every way of using half of them for selection, the best combination is chosen
there and ranked on the other half. The probability is the share of cases in which the choice falls in
the lower half. Around 50 % means that choosing by past performance was no better than chance.

**Difference in Sharpe ratios.** A paired circular block bootstrap with blocks of 21 bars. Strategy and
benchmark are resampled on the same dates.

**Random timing.** The share of random strategies that did at least as well, with the usual correction
`(1 + successes) / (1 + draws)`, so it is never zero.

**Kupiec test** (1995). Whether the number of losses beyond the value at risk matches its level.

**Diebold–Mariano test** (1995). Whether two forecasts have the same expected loss, with a variance
robust to the autocorrelation caused by overlapping labels.

## Reading them

A Sharpe ratio has a standard error close to `√(1 / years)` for small values. With 28 years of data,
that is about 0.19. Differences smaller than twice that say little, and a strategy tested on three years
has an uncertainty of about 0.6. The interface shows the standard error next to the ratio for this
reason.
