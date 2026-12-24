# Demonstration: a moving-average crossover on EUR/USD

One complete research project, from the data to the report, with the same modules that any user has. It
is also the main test of the platform. The outcome is negative, and that is the point: a good laboratory
should be able to say no.

| | |
| --- | --- |
| Data | ECB reference rate EUR/USD, 7,164 days, 4 January 1999 to 23 December 2026 |
| Definition | [`examples/ma_crossover_eurusd.json`](../examples/ma_crossover_eurusd.json) |
| Report | [PDF](../examples/eurusd_study/report.pdf), [HTML](../examples/eurusd_study/report.html) (download it and open it in a browser) |
| Record | [`examples/eurusd_study/record.json`](../examples/eurusd_study/record.json): configurations, hashes and metrics |
| Run it | `uv run qrp seed`, then `uv run qrp demo`, about 15 seconds on an Apple M5 |

## Question

Does being in EUR/USD only while its 50-day average is above the 200-day average give a better
risk-adjusted result than holding it all the time?

The parameters 50 and 200 are the textbook ones and were not chosen with this data. Execution is at the
next day's rate, with 1 basis point of commission and 1 of slippage. Data before 2016 is available for
choosing parameters, and everything after it is kept for evaluation.

## The rule, written first

The hypothesis counts as supported only if all five criteria hold. The definition was committed before
the study was run.

| | Criterion | Result | Met |
| --- | --- | --- | --- |
| a | Out-of-sample Sharpe ratio above Buy and Hold | 0.0283 against 0.0284 | No |
| b | The difference in Sharpe ratios can be told apart from zero | 0.063, 95 % interval from −0.260 to 0.370 | No |
| c | Better than strategies with random timing | p-value 0.358 | No |
| d | Walk-forward Sharpe ratio above Buy and Hold | 0.0472 against −0.0407 | Yes |
| e | Positive return with costs five times higher | 0.12 % a year | Yes |

**The hypothesis is not supported.**

## Whole period

| | Crossover | Buy and Hold |
| --- | --- | --- |
| Total return | 7.17 % | −9.45 % |
| Annual return (CAGR) | 0.25 % | −0.35 % |
| Sharpe ratio | 0.07 | 0.01 |
| Maximum drawdown | −29.05 % | −40.18 % |
| Closed trades | 22 | 1 position |

![Equity](assets/charts/equity.png)

Looking only at this table, the strategy wins. It has a higher return and a smaller drawdown. With 22
trades in 28 years, a Sharpe ratio of 0.07 has a standard error of about 0.19, so the comparison says very
little. The other tests show it.

![Price and signals](assets/charts/price-and-signals.png)

## The best parameters did not stay the best

Before 2016, the best of 63 combinations was 80/100, with a Sharpe ratio of 0.43. Afterwards the same
combination obtained −0.04.

![Sensitivity](assets/charts/sensitivity.png)

![Before and after](assets/charts/before-and-after.png)

- Each point is one combination. The rank correlation between both periods is 0.27: some relation, but too
  weak to choose with, and neighbouring combinations are almost the same strategy.
- The probability of backtest overfitting is 51.5 %: choosing the best past combination was like tossing a
  coin.
- In the walk-forward test, the chosen combinations had an average Sharpe ratio of 0.58 in the window used
  to choose them and −0.15 in the following one. Eleven different combinations were chosen in 23 windows.

## Against luck

Two hundred strategies enter at random dates, with the same time in the market and the same average holding
period. Seventy-one of them did at least as well.

![Random timing](assets/charts/random-timing.png)

There is another sign of noise. Executing every order five days later would normally weaken a real signal. Here it
raises the Sharpe ratio from 0.07 to 0.13.

## What this does not say

- It does not prove that the crossover never works. It is one currency pair, one definition and one
  history, and with this sample size only a large effect could have been detected.
- Reference rates are not tradable prices, and the interest-rate differential is not included. Over long
  periods it can be larger than all the differences in the tables.
- It is not investment advice.

## Verification

`uv run python scripts/verify_demo.py` reads the CSV of the ECB and recalculates the averages, orders,
costs and equity in plain Python, following the written methodology and not the engine's code. Total
return, CAGR, Sharpe ratio and maximum drawdown agree to more than ten decimals. The published figures are
fixed in `tests/test_demo.py`.

## Video

[`docs/assets/demo.mp4`](assets/demo.mp4) is a tour of the running application with this study.
[`scripts/record_video.py`](../scripts/record_video.py) records it. The script moves the mouse and adds the
pointer and the captions; the rest is the application, and the figures in the captions are read from the
saved experiments. To record it again, with Google Chrome and ffmpeg installed:

```bash
uv run --with playwright python scripts/record_video.py
```

### Presenting it live (3 minutes)

Preparation: `uv run qrp seed`, `uv run qrp demo` and `uv run qrp serve`, a window of 1440 × 900, and the
Overview page.

| Time | Screen | What to show and say |
| --- | --- | --- |
| 0:00 | Overview | What the platform is. Everything runs on this computer, and each dataset shows where it comes from. |
| 0:20 | Market Data, EURUSD | Real ECB data, 28 years. Show the source, its licence and the quality checks. Add the 50 and 200-day averages. |
| 0:45 | Research, the EUR/USD study | The hypothesis and the five criteria, written before running. |
| 1:05 | Experiments, first record | The equity curve looks good. Point at 22 trades and at the standard error of the Sharpe ratio. |
| 1:30 | Experiments, out-of-sample | The timeline shows which data was used to choose. The best parameters fail afterwards. |
| 1:55 | Experiments, walk-forward | 23 windows: grey in training, blue afterwards. |
| 2:15 | Experiments, stress tests | Random timing. A third of the random strategies do as well. |
| 2:35 | Reports | Open the HTML report and read the conclusion: not supported. |
| 2:50 | Experiment, *Reproduce* | Run it again: the results are identical. |
