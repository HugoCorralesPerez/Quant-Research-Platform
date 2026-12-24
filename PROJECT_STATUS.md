# Project status

Last updated: 24 December 2026. Version 0.1.0, not published.

## Acceptance criteria

| # | Criterion | State | How it was checked |
| --- | --- | --- | --- |
| 1 | The application starts locally | Met | Installed from a clean copy of the repository and opened in a browser |
| 2 | Datasets can be imported | Met | A CSV with 1,499 bars imported through the running application; tests of formats and errors |
| 3 | Data quality is validated | Met | Over twenty checks, each with a test; WTI is blocked because of its negative price in 2020 |
| 4 | Indicators are calculated | Met | 19 indicators, against known values and with causality tests |
| 5 | Strategies can be configured | Met | Library, rule builder and Python editor |
| 6 | Backtests run | Met | Every library strategy run on an imported file |
| 7 | Costs are included | Met | Commission, slippage and financing, reconciled with equity in random tests |
| 8 | Metrics are correct | Met | Tests against definitions and reference libraries, and an independent calculation of the demo |
| 9 | There are benchmarks | Met | Buy and Hold with the same costs, or any other dataset |
| 10 | Out-of-sample validation | Met | Holdout and walk-forward |
| 11 | Portfolios are optimised | Met | Five methods, against closed forms and a dense grid |
| 12 | Monte Carlo simulation | Met | Four methods, against theoretical results |
| 13 | Experiments are saved | Met | With configuration, data hashes, code version and environment |
| 14 | Experiments are compared | Met | With a warning when the comparison is not valid |
| 15 | Reports are exported | Met | HTML, PDF, Excel and JSON |
| 16 | The complete demo works | Met | `tests/test_demo.py` runs it from an empty folder |
| 17 | The main tests pass | Met | More than 450 Python tests and 30 interface tests |
| 18 | The documentation is reproducible | Met | Commands run in a clean copy; tests check links, formulas and published figures |
| 19 | GitHub Actions works | **Not verified** | Its commands pass in a clean copy on macOS with Python 3.12. The workflow has never run on GitHub because the repository has not been published |
| 20 | Limitations are documented | Met | README, and a section in each document |

## Not verified

- **Linux.** Everything was developed and tested on macOS with Apple silicon. The workflow will be the first run
  on Linux. Small differences in the last decimals of optimisers and tree models are possible there.
- **Bitstamp in the long term.** The connector downloaded daily and hourly BTC/USD bars on 24 December 2026. There is
  no automated test against the service, which can change without notice.
- **Browsers** other than those based on Chromium.
- **Screen readers.** Keyboard, focus, contrast and labels were taken into account, without a test by a person who
  uses one.

## Known limitations

- No real equity data in the repository.
- No interest-rate differential in currencies, exchange calendars, market impact or partial fills.
- Custom Python has no memory limit, and on Linux the system does not block its network access.
- An analysis blocks its request until it finishes. The longest one, the complete study, takes about 15 seconds.
- HTML reports weigh between 2 and 4 MB, because they include the chart library and the fonts to work offline.

## Next steps

1. Publish the repository, if its owner decides to, and check the workflow.
2. The items in the [roadmap](README.md#18-roadmap), starting with the interest-rate differential.
3. Record the demo video with the script in [docs/DEMO.md](docs/DEMO.md).

## Continuing the work

Start with [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) and the
[decision records](docs/architecture/README.md). Any change that alters the figures of the demo makes
`tests/test_demo.py` fail. If the change is intended, update the test, run `scripts/build_example.py` and explain it in
the [changelog](CHANGELOG.md).
