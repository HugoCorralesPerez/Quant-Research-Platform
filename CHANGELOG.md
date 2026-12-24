# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

First version, 0.1.0.

### Added

- Market data: CSV and Parquet import, ECB, EIA and Bitstamp connectors, synthetic universe, immutable versions
  and quality checks.
- Research workspace with investigations, isolated notebook and studies with a decision rule written first.
- Strategy library, rule builder, Python strategies and look-ahead audit.
- Event-driven backtesting engine with costs, financing, risk rules and several assets.
- Holdout, walk-forward, probability of overfitting, deflated Sharpe ratio, stress tests and random timing.
- Portfolio optimisation, risk analysis, Monte Carlo simulation and machine learning laboratory.
- Experiments that can be compared and reproduced, and reports in HTML, PDF, Excel and JSON.
- EUR/USD study with real data, included as an example.
- Video of the application and the script that records it.

### Fixed

- The interface could not save or run anything when the server used a port other than 8000.

### Changed during development

Decisions that affect results, listed because a reader may wonder about them:

- Student-t simulations match the mean, variance and kurtosis of the returns. The first version used maximum
  likelihood, which doubled the volatility of strategies that are often out of the market.
- The machine learning conclusion distinguishes "worse than the reference" from "no clear difference". Before,
  both appeared as "not better".
- Criteria *a* and *d* of a study show four decimals. With three, 0.0283 and 0.0284 looked equal. The rule and
  the outcome did not change.
