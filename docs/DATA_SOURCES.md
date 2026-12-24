# Data sources

## Summary

| Source | Series | Real | In the repository | Terms |
| --- | --- | --- | --- | --- |
| European Central Bank | Eight currencies against the euro (12 series, counting reciprocals), daily, 1999 onwards | Yes | Yes | [Free use with attribution](https://www.ecb.europa.eu/services/disclaimer/); derived data must be identified |
| US Energy Information Administration | WTI, Brent and Henry Hub spot prices, daily | Yes | Yes | [Public domain](https://www.eia.gov/about/copyrights_reuse.php), acknowledgement requested |
| Synthetic universe | 6 invented assets, daily, plus one hourly | **No** | Generated on demand | Part of this repository |
| Bitstamp | BTC, ETH, LTC and XRP in dollars | Yes | **Never** | Downloaded by the user; redistribution terms not verified |
| Your own files | CSV or Parquet | — | Never | Whatever licence the user has |

The terms were read on 2026-12-24. The alternatives that were examined and rejected, and why, are in
[ADR 0005](architecture/0005-data-licensing.md).

`data/bundled/manifest.json` records the address, download time and SHA-256 of each bundled file. To
refresh them with the latest prices run `uv run python scripts/refresh_bundled_data.py`.

## What each source can and cannot support

**ECB reference rates.** One value per day, published around 16:00 CET from a concertation between
central banks. They are not prices at which anyone traded. Because there is no open, high or low,
orders are filled at the next close, a stop is only checked at the close and exits at the following
one, and indicators that need a range, such as ATR, are refused. Series
such as `USDEUR` are the reciprocal of the published rate and are marked as derived. Spot rates exclude
the interest-rate differential, which matters for positions held for months; every result warns about
it.

**EIA spot prices.** Physical spot prices, not a tradable instrument. Holding a commodity involves
storage and roll costs that are not in the series. WTI had a negative price on 20 April 2020: the
quality engine reports it as critical and backtests over that date are refused by default, because a
return from a negative price has no meaning.

**Synthetic universe.** Six invented assets from a one-factor model with GARCH(1,1) volatility and
Student-t shocks, simulated on an intraday grid so that open, high, low and close come from one path.
There are no holidays, dividends, splits or structural breaks. They exist to test the platform and to
show features that need volume or intraday ranges. They say nothing about markets. The interface marks
them with a hatched pattern and a label, reports carry a notice, and mixing them with real series
produces a warning.

**Bitstamp.** Free, without an account. One exchange, so prices and volume can differ from the wider
market. The connector drops the bar in progress, whose close is still provisional.

There is no real equity data in the repository because no free source was found whose terms clearly allow
redistribution. Import your own files for that.

## Importing files

*Market Data → Import* or `POST /api/datasets/import`. The importer recognises common column names and
delimiters and shows a preview before storing anything. It refuses to guess in two cases:

- **Ambiguous dates.** If every date in the file is valid both as day/month and month/day, it asks.
- **Price basis.** Whether prices are adjusted for splits and dividends must be stated. "Unknown" is
  accepted for equities, with a warning in every result.

Rows are sorted and repeated timestamps removed; if the repeated rows differ, the report is critical. Prices are never changed, interpolated or filled. Every
repair is listed in the quality report.

## Quality checks

A series receives one of three states. *Fail* means that returns or fills computed from it would be
wrong, and blocks any analysis unless the user overrides it.

| Check | Severity |
| --- | --- |
| Missing, infinite, zero or negative prices | Critical |
| High below low, or open or close outside the range | Critical above 0.5 % of bars, otherwise warning |
| A jump that looks like an unadjusted split | Critical |
| Two different rows for the same time | Critical |
| Text where a number is expected, future dates, mixed currencies | Critical |
| Bars that do not match the declared frequency | Critical |
| Prices declared as total return whose adjusted close is different | Critical |
| Extreme returns, measured against the median absolute deviation | Warning |
| Long runs of identical prices, long gaps, weekend bars, intraday gaps | Warning |
| Zero or missing volume, unknown price basis, short history | Warning |
| Volume spikes, prices that exclude dividends | Information |

Extreme returns are reported and never removed. A crash is data.

## Limits

- No exchange calendars. Gaps are judged from the spacing of the series itself, so a missing holiday
  and a missing trading day look the same.
- No point-in-time universe. If imported stocks were chosen because they exist today, results contain
  survivorship bias that the platform can mention but not measure.
- No currency conversion between assets in a portfolio. Assets quoted in different currencies are
  refused together.
