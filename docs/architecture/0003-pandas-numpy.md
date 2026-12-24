# 0003 — pandas and NumPy rather than Polars

**Status:** accepted

Polars is faster on wide scans, but the workload here is many small time-indexed series feeding
statsmodels, scikit-learn and SciPy, all of which take pandas or NumPy. A label-aligned
`DatetimeIndex` also makes misalignment visible, which matters more than speed in this domain.

Hot loops (the engine, Monte Carlo) work on raw arrays, so pandas is not on the critical path.

VectorBT, QuantStats, PyPortfolioOpt and Optuna were evaluated and left out. Metrics, optimisers and
the walk-forward harness are the substance of this project; delegating them would hide exactly what
needs to be reviewed. SciPy supplies the numerical solver and scikit-learn the estimators.
