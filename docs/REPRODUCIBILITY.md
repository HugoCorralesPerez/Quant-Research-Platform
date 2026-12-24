# Reproducibility

## What an experiment records

| Item | How |
| --- | --- |
| Data | Version and SHA-256 of the content of each series, with source and period |
| Configuration | The complete JSON, including defaults, and its hash |
| Strategy code | For a Python strategy, the source text itself |
| Randomness | Every seed is part of the configuration |
| Code | Package version, git commit, and whether `src/` had uncommitted changes |
| Environment | Python, platform, and versions of NumPy, pandas, SciPy, scikit-learn and statsmodels |
| Result | The full result, headline metrics and a hash |

Name, notes and tags can be edited later. Configuration and results cannot.

Saving always runs the calculation on the server. A result shown on screen is not accepted as input.

## Repeating one

*Experiments → Reproduce*, or:

```bash
uv run qrp reproduce 1
```

The experiment runs again from its record and the new result is compared with the stored one. Identical
means equal hashes of the full result, and not merely similar metrics. If they differ, the platform shows
which metrics changed, by how much, and whether the code or the environment is different.

Results are rounded to nine significant digits before hashing, which absorbs the last bits of floating
point. Different processors or library versions can still produce differences beyond that, above all in
optimisers and tree models.

## Data versions

Datasets are immutable. Importing or downloading different content creates a new version, and old
experiments keep pointing to the one they used. Importing identical content does nothing. The hash is
checked when a series is loaded, so a modified file is detected.

## The published study

```bash
uv run qrp seed
uv run qrp demo
uv run python scripts/verify_demo.py
```

The first two commands rebuild the EUR/USD study in [DEMO.md](DEMO.md) from the CSV in the repository. The
third recalculates its main figures without the engine. `tests/test_demo.py` fails if any of the published
numbers changes.

`uv run python scripts/build_example.py` regenerates `examples/eurusd_study` and the charts, and
`uv run python scripts/screenshots.py` regenerates the screenshots, and
`uv run --with playwright python scripts/record_video.py` the video.

## Deciding before looking

A reproducible result can still come from trying a hundred variants. For questions that matter, write the
hypothesis and the rule for judging it in an investigation before running anything. *Research → New study*
does this in order: it records the hypothesis and five criteria, runs four experiments, and applies the
criteria. The git history shows that the definition of the published study was committed before its
results.
