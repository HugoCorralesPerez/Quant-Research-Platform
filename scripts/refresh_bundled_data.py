"""Download the redistributable datasets and write them to data/bundled.

    uv run python scripts/refresh_bundled_data.py

Refreshing changes the data hashes, so the demo results change too. Rebuild the demo afterwards.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pandas as pd

from qrp.config import get_settings
from qrp.data.sources import ecb, eia
from qrp.data.sources.base import http_get

CURRENCIES = ["USD", "JPY", "GBP", "CHF", "AUD", "CAD", "NOK", "SEK"]


def main() -> None:
    out = get_settings().bundled_dir
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor() as pool:
        wide_future = pool.submit(ecb.download)
        energy_futures = {
            symbol: pool.submit(lambda url=url: eia.parse_xls(http_get(url).content))
            for symbol, (_, url) in eia.SERIES.items()
        }
        wide = wide_future.result()[CURRENCIES]
        energy = pd.DataFrame({k: f.result() for k, f in energy_futures.items()})
    wide.index.name = energy.index.name = "Date"
    wide.to_csv(out / "ecb_reference_rates.csv", date_format="%Y-%m-%d")
    energy.to_csv(out / "eia_energy_spot.csv", date_format="%Y-%m-%d")
    now = datetime.now(UTC).isoformat(timespec="seconds")
    meta = {
        "ecb_reference_rates.csv": {
            "source": ecb.INFO.attribution,
            "url": ecb.URL,
            "license": ecb.INFO.license,
        },
        "eia_energy_spot.csv": {
            "source": eia.INFO.attribution,
            "url": ", ".join(url for _, url in eia.SERIES.values()),
            "license": eia.INFO.license,
        },
    }
    for name, info in meta.items():
        info["downloaded_at"] = now
        info["sha256"] = hashlib.sha256((out / name).read_bytes()).hexdigest()
    (out / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"ECB  {len(wide)} rows, {wide.index[0].date()} to {wide.index[-1].date()}")
    print(f"EIA  {len(energy)} rows, {energy.index[0].date()} to {energy.index[-1].date()}")


if __name__ == "__main__":
    main()
