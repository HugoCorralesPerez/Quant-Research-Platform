![Quant Research Platform](docs/assets/logo.svg)

[![CI](https://github.com/HugoCorralesPerez/Quant-Research-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/HugoCorralesPerez/Quant-Research-Platform/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

A quantitative research laboratory that runs on your own computer. It takes an idea from raw prices to a
documented conclusion: data quality, strategy, backtest, out-of-sample validation, portfolio, risk and a
report that anyone can reproduce.

It was built around one question: *how do I know that this result is not an accident?*

![Tour of the application](docs/assets/demo.gif)

The whole tour, a minute and a half with captions and no sound (also in [`docs/assets/demo.mp4`](docs/assets/demo.mp4)):

https://github.com/user-attachments/assets/c412e8de-8456-4b01-838a-b8a5826b3509

> For research and education only. It does not connect to brokers, does not send orders and does not give
> investment advice.

## 1. Project overview

Producing a good-looking backtest is easy. A few lines of code, a couple of hours choosing parameters, and
almost any market offers an attractive equity curve. QRP is designed to make that harder:

- A signal at the close of a day cannot be executed at that same close.
- Every chart says which data was used to choose and which was kept aside to judge.
- Results are compared with Buy and Hold, with random timing and with the number of variants tried.
- Problems in the data stop the analysis or travel with the result as warnings.
- Everything saved can be run again and compared with the original.

The included study applies all of this to a classic strategy, a moving-average crossover on EUR/USD with 28
years of real data. The equity curve looks better than the benchmark, and the conclusion is that
**the hypothesis is not supported**. [Read it here](docs/DEMO.md).

## 2. Key features

| Module | What it does |
| --- | --- |
| Market data | Imports CSV and Parquet, downloads from public sources, and keeps immutable versions with their origin and licence |
| Data quality | Over twenty checks. Critical problems block a backtest unless the user accepts them explicitly |
| Research workspace | Hypothesis, notebook with isolated Python, statistical tests, and studies with a decision rule written first |
| Strategies | Seven ready to use plus a random reference, a rule builder without code, and a Python editor, all with a look-ahead audit |
| Backtesting | Bar-by-bar engine with separate signals, orders and fills; costs, financing, stops, short positions and several assets |
| Validation | Parameter maps, holdout, walk-forward, probability of overfitting, deflated Sharpe ratio, stress and random timing |
| Portfolio | Equal weight, minimum variance, risk parity, maximum Sharpe and mean-variance, simulated over time with costs |
| Risk | VaR and expected shortfall with their own backtest, risk contributions, stress, scenarios and limits with alerts |
| Machine learning | Three model families with purged validation, always against forecasts that need no learning |
| Monte Carlo | Four methods with their assumptions side by side |
| Experiments | Configuration, data hashes, code version and result; search, compare and reproduce |
| Reports | HTML that works offline, PDF, Excel and JSON |

## 3. Screenshots

All of them show the application running on the real data included in the repository. They are produced by
[`scripts/screenshots.py`](scripts/screenshots.py), and the video by [`scripts/record_video.py`](scripts/record_video.py).

![Overview](docs/assets/screenshots/overview.png)

| | |
| --- | --- |
| ![Market data](docs/assets/screenshots/market-data.png) Prices with their source, licence and quality | ![Research](docs/assets/screenshots/research.png) A study: hypothesis, criteria and conclusion |
| ![Strategy lab](docs/assets/screenshots/strategy-lab.png) Strategies: ready to use, with rules or in Python | ![Out-of-sample](docs/assets/screenshots/out-of-sample.png) Parameters chosen before 2016, tested afterwards |
| ![Backtest](docs/assets/screenshots/backtest.png) Backtest of the declared parameters | ![Walk-forward](docs/assets/screenshots/walk-forward.png) Walk-forward: hollow bars choose, solid bars judge |
| ![Stress tests](docs/assets/screenshots/robustness.png) Costs, delays, noise and random timing | ![Risk](docs/assets/screenshots/risk.png) Risk Center with limits |
| ![Portfolio](docs/assets/screenshots/portfolio.png) Four allocation methods, simulated with costs | ![Experiments](docs/assets/screenshots/experiments.png) Every saved result, ready to compare or repeat |
| ![Monte Carlo](docs/assets/screenshots/monte-carlo.png) Monte Carlo with four methods | ![Machine learning](docs/assets/screenshots/machine-learning.png) A model that is worse than its reference, and says so |

## 4. Architecture

![Architecture](docs/assets/architecture.svg)

One Python package, one React application and a local folder. Prices are stored in Parquet and everything
else in SQLite. The analysis packages do not depend on the API or the interface. More in
[ARCHITECTURE.md](docs/ARCHITECTURE.md), and the reasons behind the main decisions in the
[decision records](docs/architecture/README.md).

## 5. Technology stack

| | |
| --- | --- |
| Calculation | Python 3.12+, NumPy, pandas, SciPy, scikit-learn, statsmodels |
| Server | FastAPI, Pydantic, SQLAlchemy, SQLite, Parquet |
| Interface | React 19, TypeScript, Vite, React Query, Apache ECharts |
| Quality | pytest, Hypothesis, mypy, Ruff, Vitest, ESLint, GitHub Actions |

The backtesting engine, metrics, optimisers and validation methods are written here and not taken from a
library, because they are the part that has to be understood and reviewed.

## 6. Installation

Requirements: [uv](https://docs.astral.sh/uv/) and Node.js 22 or later, on macOS or Linux.

```bash
git clone https://github.com/HugoCorralesPerez/Quant-Research-Platform.git
```

```bash
cd Quant-Research-Platform
```

```bash
uv sync
```

```bash
npm --prefix frontend ci && npm --prefix frontend run build
```

## 7. Configuration

Nothing needs to be configured. Optional settings are read from environment variables or from a `.env` file:

| Variable | Default | Use |
| --- | --- | --- |
| `QRP_DATA_DIR` | `data` | Folder for datasets, database and reports |
| `QRP_PORT` | `8000` | Port of the server |
| `QRP_NETWORK_ENABLED` | `true` | `false` prevents any download |
| `QRP_MAX_UPLOAD_MB` | `50` | Largest file that can be imported |
| `QRP_SANDBOX_TIMEOUT_S` | `20` | CPU time for custom Python code |

There are no API keys. All the sources work without an account.

## 8. Quick start

```bash
uv run qrp seed
```

```bash
uv run qrp demo
```

```bash
uv run qrp serve --open
```

The first command registers the included datasets. The second runs the complete EUR/USD study, in about 15
seconds. The third opens the application at `http://127.0.0.1:8000`.

## 9. Example research workflow

![Workflow](docs/assets/workflow.svg)

1. **Market Data**: choose EUR/USD and look at its quality and its limitations.
2. **Research → New study**: write the hypothesis. The five criteria for judging it are shown before
   anything runs.
3. The platform runs four experiments: the declared parameters over the whole period, a holdout, a
   walk-forward test and the stress tests.
4. It applies the criteria, writes the conclusion and generates the report.

The result for a 50/200 crossover between 1999 and 2026:

| Criterion | Result | Met |
| --- | --- | --- |
| Out-of-sample Sharpe above Buy and Hold | 0.0283 against 0.0284 | No |
| Sharpe difference distinguishable from zero | 95 % interval from −0.26 to 0.37 | No |
| Better than random timing | p-value 0.358 | No |
| Walk-forward Sharpe above Buy and Hold | 0.047 against −0.041 | Yes |
| Positive return at five times the costs | 0.12 % a year | Yes |

![Equity](docs/assets/charts/equity.png)

[Full demonstration](docs/DEMO.md) · [PDF report](examples/eurusd_study/report.pdf) ·
[Definition of the study](examples/ma_crossover_eurusd.json)

## 10. Backtesting methodology

The strategy decides with data up to the close of day *t*, and the order is filled at the open or close of
day *t + 1*. A gap through a stop fills at the open and not at the stop price. If a bar touches both the stop and
the target, the stop is assumed and the case is counted. Costs apply to the benchmark too.

The engine is checked in three ways: against a second implementation that exists only in the tests, with
property-based tests of its accounting, and against a calculation in plain Python of the published study.
All the assumptions are in [BACKTESTING_METHODOLOGY.md](docs/BACKTESTING_METHODOLOGY.md).

## 11. Performance metrics

More than thirty metrics with their formula, units and conventions, which the interface shows next to each
one. The Sharpe ratio is always accompanied by its standard error. A metric that cannot be calculated is
left empty with the reason. See [PERFORMANCE_METRICS.md](docs/PERFORMANCE_METRICS.md).

## 12. Portfolio optimization

Five methods, with limits per asset and shrinkage estimators. The analysis shows how much the weights change
when the same history is resampled, and the simulation re-estimates everything at each date with earlier
data only. See [PORTFOLIO_OPTIMIZATION.md](docs/PORTFOLIO_OPTIMIZATION.md).

## 13. Risk analytics

Historical, normal and Cornish–Fisher VaR, expected shortfall, Kupiec's test, risk contributions, volatility
and correlation stress, worst historical periods and scenarios defined by the user. Limits produce visual
alerts and never recommendations. See [RISK_MANAGEMENT.md](docs/RISK_MANAGEMENT.md).

## 14. ML methodology

Training always comes before validation, labels that overlap are removed, and the final test is used once.
Each model is compared with a trivial forecast through a Diebold–Mariano test, and its predictions are traded
with costs. See [MACHINE_LEARNING.md](docs/MACHINE_LEARNING.md).

## 15. Data sources

| Source | Content | Included |
| --- | --- | --- |
| European Central Bank | Eight currencies against the euro since 1999 | Yes |
| US Energy Information Administration | WTI, Brent and natural gas | Yes |
| Synthetic universe | Six invented assets, always marked as such | Generated |
| Bitstamp | Cryptocurrencies | Downloaded by the user |
| Your files | CSV or Parquet | — |

Source: European Central Bank. Source: U.S. Energy Information Administration. Terms, limitations and rejected
sources are in [DATA_SOURCES.md](docs/DATA_SOURCES.md).

## 16. Testing

```bash
uv run pytest -n auto
```

```bash
npm --prefix frontend run check
```

The suite covers calculations with known results, statistical properties, look-ahead, security of the custom
code and the complete demo. Details in [DEVELOPMENT.md](docs/DEVELOPMENT.md).

## 17. Limitations

- **There is no real equity data in the repository.** No free source was found whose terms clearly allow
  redistribution. Import your own files.
- **ECB rates are not tradable prices**, and the interest-rate differential is not included.
- **Execution is simplified**: constant slippage, no market impact, no liquidity limits, no taxes.
- **Survivorship bias cannot be corrected** if the imported universe only contains companies that exist today.
- **Daily and hourly bars, not ticks.** Up to 30 assets per backtest.
- **Custom Python is isolated, not secured.** Do not run code you do not trust. On Linux, network access is not
  blocked by the operating system.
- **One user, one computer.** There is no authentication, and the server should not be exposed to a network.
- No statistical method replaces new data. A strategy that passes every test here can still fail.

## 18. Roadmap

Not implemented yet, in order of interest:

1. Interest-rate differential for currencies.
2. Exchange calendars.
3. Slippage that depends on volatility and volume.
4. Optimisation with turnover costs.
5. Models trained on several assets.

Current status, with what has been verified and what has not, in [PROJECT_STATUS.md](PROJECT_STATUS.md).

## 19. Contributing

Corrections of methodology are especially welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). To report a vulnerability, see [SECURITY.md](SECURITY.md).

## 20. License

[MIT](LICENSE). Bundled data, fonts and libraries keep their own terms, listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
