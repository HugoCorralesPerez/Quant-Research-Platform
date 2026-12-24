# Third-party notices

The code of this repository is under the [MIT licence](LICENSE). These parts are not.

## Data in `data/bundled`

- **ECB euro foreign exchange reference rates.** Source: European Central Bank. Free use if reproduced
  accurately, cited, and modifications are stated. Modifications: eight currencies selected, layout changed
  to one column per series. Series such as `USDEUR` are calculated by the platform as reciprocals.
  <https://www.ecb.europa.eu/services/disclaimer/>
- **Spot prices of WTI, Brent and Henry Hub.** Source: U.S. Energy Information Administration. Public domain.
  <https://www.eia.gov/about/copyrights_reuse.php>

Neither institution endorses this project.

## Files in `src/qrp/reporting/assets`, included in every HTML report

- **Apache ECharts**, Apache License 2.0. `echarts-LICENSE.txt` and `echarts-NOTICE.txt`.
- **IBM Plex Sans** and **IBM Plex Sans Condensed**, SIL Open Font License 1.1. `ibm-plex-LICENSE.txt`.

## Libraries

Python and JavaScript dependencies are not in the repository. They are installed from `uv.lock` and
`frontend/package-lock.json`, with their own licences. The interface bundles React, React Router and React
Query (MIT), ECharts (Apache 2.0), ZRender (BSD 3-Clause), Lucide icons (ISC) and IBM Plex (OFL 1.1).
