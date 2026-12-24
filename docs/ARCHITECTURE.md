# Architecture

QRP is one Python package, one React application and one local folder of data. There are no external
services: `uv run qrp serve` starts a single process that answers the API and serves the interface.

![Architecture](assets/architecture.svg)

## Layers

Imports go downwards only. The analysis packages know nothing about HTTP, the database or the
interface, so each of them can be used and tested as a plain library.

| Layer | Packages | Responsibility |
| --- | --- | --- |
| Entry points | `api`, `cli` | Validate input, call a service, return JSON or text |
| Records | `experiments`, `research`, `reporting` | Save runs, investigations and reports; reproduce them |
| Analysis | `backtest`, `validation`, `portfolio`, `risk`, `montecarlo`, `ml`, `strategies`, `indicators`, `analytics` | All the calculations |
| Data | `data` | Import, download, check, version and resample price series |
| Base | `core`, `db`, `config` | Types, errors, hashing, provenance, sessions, settings |

## Types that hold the system together

- **`Bars`** (`core/types.py`) is an immutable price series together with what is needed to interpret
  it: symbol, currency, frequency, asset class, price basis (raw, split adjusted, total return, spot
  rate), whether it is real, derived or synthetic, and whether it only has closing prices. Analyses
  take `Bars`, not data frames, so a series cannot lose its context on the way.
- **`BacktestConfig`** (`backtest/config.py`) describes a run completely. Unknown fields are rejected.
  Every other analysis embeds it, so a sweep, a walk-forward test and a Monte Carlo simulation of the
  same strategy start from the same definition.
- **`RUNS`** (`experiments/runs.py`) maps each kind of run to its configuration model, its function
  and its headline metrics. The API, the command line and the experiment store all go through this
  table, so there is a single way to run anything.

## What happens when a backtest is saved

1. The API parses the JSON into a `BacktestConfig` and rejects contradictory settings.
2. The catalogue loads the dataset versions and checks their content hash.
3. The quality engine examines the requested period. Critical problems stop the run unless the user
   overrides them, and the override becomes part of the record.
4. The strategy produces one target per bar from data up to that bar.
5. The engine turns targets into orders, fills, trades and an equity curve.
6. The metrics are calculated from the equity curve, once, in `analytics/metrics.py`.
7. The store records configuration, data hashes, environment, code version, metrics and full result.

The interface never sends results to be stored. The server recalculates them, so a record cannot
contain numbers that the engine did not produce.

## Storage

```
data/
  bundled/   redistributable source files with a manifest (committed)
  store/     one Parquet file per dataset version, named by content hash (ignored by git)
  db/        SQLite: datasets, quality reports, experiments, investigations, reports (ignored)
  reports/   exported HTML, PDF, Excel and JSON files (ignored)
```

## Interface

React 19 and TypeScript, with React Query for server state, React Router for navigation and ECharts
for charts. There is no component library: the tokens in `frontend/src/styles` and about a dozen
components in `frontend/src/ui` cover what the application needs. Pages load on demand.

Metric names, units, formulas and notes come from the API, so the interface, the reports and
[PERFORMANCE_METRICS.md](PERFORMANCE_METRICS.md) cannot disagree about a definition.

## Security model

The server is meant for one person on one machine. It listens on `127.0.0.1`, validates the `Host` and
`Origin` headers and sends a strict content security policy. There is no authentication. User code runs
in a restricted child process, which is a protection against mistakes and not a security boundary; see
[ADR 0006](architecture/0006-custom-code-isolation.md) and [SECURITY.md](../SECURITY.md).

## Decisions

The reasons behind the main choices, with the alternatives considered, are in
[docs/architecture](architecture/README.md).
