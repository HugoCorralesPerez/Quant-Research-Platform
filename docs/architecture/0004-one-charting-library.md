# 0004 — One charting library

**Status:** accepted

The dashboard and the exported HTML reports both use Apache ECharts. It handles candlesticks,
heatmaps, linked zoom and tens of thousands of points on canvas, and a single minified file can be
inlined in a report so that it opens offline.

- **Plotly** adds roughly 4 MB to every report and is slower with long series.
- **Lightweight Charts** is excellent for prices but has no heatmaps, histograms or scatter plots,
  so it would have required a second library.

Matplotlib is used only for the PDF tear sheet and the figures in the documentation, where static
vector output is the point.
