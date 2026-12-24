# Architecture decision records

Each record states the decision, what else was evaluated, and what it costs us.

| ADR | Decision |
| --- | --- |
| [0001](0001-own-backtesting-engine.md) | Write the backtesting engine instead of wrapping VectorBT or Backtrader |
| [0002](0002-storage.md) | Parquet for prices, SQLite for metadata, no DuckDB or PostgreSQL yet |
| [0003](0003-pandas-numpy.md) | pandas + NumPy rather than Polars |
| [0004](0004-one-charting-library.md) | ECharts for the dashboard and the HTML reports |
| [0005](0005-data-licensing.md) | Only redistributable data is committed |
| [0006](0006-custom-code-isolation.md) | Custom Python runs in a restricted subprocess |
