# Development

## Requirements

- [uv](https://docs.astral.sh/uv/), which installs Python 3.12 or later if needed.
- Node.js 22 or later, to build the interface.
- macOS or Linux. Developed on macOS. Windows has not been tested, and custom Python code cannot run there
  because it depends on Unix resource limits.

## Setup

```bash
uv sync
```

```bash
npm --prefix frontend ci
```

```bash
npm --prefix frontend run build
```

```bash
uv run qrp seed
```

```bash
uv run qrp serve
```

For interface work, keep `uv run qrp serve` running and start `npm --prefix frontend run dev` in another
terminal. Vite listens on port 5173 and forwards `/api` to port 8000.

## Checks

| Command | What it checks |
| --- | --- |
| `uv run ruff check .` and `uv run ruff format --check .` | Style and common mistakes |
| `uv run mypy` | Types; every function must be annotated |
| `uv run pytest -n auto` | All the Python tests, including the complete demo |
| `npm --prefix frontend run check` | Prettier, ESLint, Vitest, TypeScript and build |
| `uv run pip-audit` and `npm --prefix frontend audit` | Known vulnerabilities in dependencies |

`.github/workflows/ci.yml` runs the same commands.

## Tests

| File | Subject |
| --- | --- |
| `test_engine.py` | Fills, costs, stops and accounting, with cases by hand, random properties and a second engine |
| `test_metrics.py` | Each metric against its definition or a reference library |
| `test_indicators.py`, `test_strategies.py` | Known values, and causality of every indicator and strategy |
| `test_validation.py` | Look-ahead audit, sweeps, walk-forward, overfitting and robustness |
| `test_portfolio_risk_mc.py` | Optimisers against closed forms, risk measures, and simulations against theory |
| `test_ml.py` | Splits without overlap, no skill on random data, skill when a signal is planted |
| `test_data.py` | Import, quality checks, resampling and versions |
| `test_sandbox.py` | What custom code can and cannot do |
| `test_experiments.py`, `test_api.py` | Saving, reproducing, comparing, reports and HTTP behaviour |
| `test_demo.py` | The published study |

The tests never use the network. A test that needs data builds it or uses the bundled files.

## Adding things

**A strategy** goes in `src/qrp/strategies/library.py`: a function from `Bars` and parameters to one target
per bar, and an entry with its hypothesis, parameters and limitations. The causality tests cover it
automatically.

**An indicator** goes in `src/qrp/indicators/core.py`, and its parameters and range in `registry.py`. It appears
in the chart, the rule builder and the notebook.

**A metric** goes in `src/qrp/analytics/metrics.py` with label, unit, formula and note. Add the row to
[PERFORMANCE_METRICS.md](PERFORMANCE_METRICS.md); a test compares both.

**A data source** is a module in `src/qrp/data/sources` with an `INFO` that states licence and limitations.
Read the provider's terms first and write the conclusion in [DATA_SOURCES.md](DATA_SOURCES.md).

## Conventions

- Calculations do not read configuration, time or the database. What they need arrives as arguments.
- Every random calculation takes a seed.
- Errors for the user are subclasses of `QRPError`, with a message that says what to do.
- Interface colours always mean something: series, state or type of evidence. Controls are neutral.
