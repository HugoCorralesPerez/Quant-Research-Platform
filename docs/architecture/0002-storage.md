# 0002 — Parquet for prices, SQLite for metadata

**Status:** accepted

Prices are immutable, columnar and read in full, so each dataset version is one Parquet file named
by the SHA-256 of its canonical content. Metadata, quality reports, experiments and investigations
are relational and small, so they live in SQLite through SQLAlchemy.

- **PostgreSQL** would add a service to install for a single-user local tool. The SQLAlchemy layer
  uses no SQLite-specific SQL, so the move is a connection string away.
- **DuckDB** is excellent for ad-hoc SQL over many Parquet files. No feature needs it today: the
  largest supported series fits in memory many times over. Adding it now would mean two query paths
  for the same data.

Content addressing gives version control of data for free: importing identical content is a no-op,
and an experiment that stores a hash can always prove which bytes it used.
