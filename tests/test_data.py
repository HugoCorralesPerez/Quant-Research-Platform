"""Import, normalisation, quality checks, storage and resampling."""

from __future__ import annotations

import io

import numpy as np
import pandas as pd
import pytest

from qrp.config import Settings
from qrp.core.errors import ConfigError, DataError
from qrp.core.hashing import frame_hash
from qrp.core.types import AssetClass, Frequency, PriceBasis, periods_per_year
from qrp.data.bundled import load_bundled, seed
from qrp.data.catalog import Catalog
from qrp.data.importers import normalise, read_csv, read_parquet
from qrp.data.quality import assess, assess_import
from qrp.data.resample import resample
from qrp.data.sources import synthetic
from qrp.db.session import Database
from tests.conftest import make_bars, random_bars


@pytest.fixture
def catalog(tmp_path) -> Catalog:
    return Catalog(Database(Settings(data_dir=tmp_path)))


def codes(report) -> dict[str, str]:
    return {i.code: i.severity for i in report.issues}


class TestCsvParsing:
    def test_standard_file(self) -> None:
        raw = read_csv(
            "Date,Open,High,Low,Close,Volume\n2024-01-02,1,3,0.5,2,10\n2024-01-03,2,4,1,3,20\n"
        )
        assert raw.frame["close"].tolist() == [2, 3]
        assert not raw.close_only
        assert raw.has_volume
        assert str(raw.frame["timestamp"].dt.tz) == "UTC"

    def test_european_file(self) -> None:
        raw = read_csv("Fecha;Cierre\n31/01/2024;1.234,50\n01/02/2024;1.300,00\n", decimal=",")
        assert raw.frame["close"].tolist() == [1234.5, 1300]
        assert raw.frame["timestamp"].dt.strftime("%Y-%m-%d").tolist() == [
            "2024-01-31",
            "2024-02-01",
        ]
        assert raw.close_only

    def test_ambiguous_dates_are_refused(self) -> None:
        text = "date,close\n03/04/2024,1\n05/06/2024,2\n"
        with pytest.raises(DataError, match="ambiguous"):
            read_csv(text)
        raw = read_csv(text, date_format="%d/%m/%Y")
        assert raw.frame["timestamp"].dt.month.tolist() == [4, 6]

    def test_epoch_timestamps(self) -> None:
        for scale in (1, 1000):
            raw = read_csv(f"timestamp,close\n{1704067200 * scale},1\n{1704153600 * scale},2\n")
            assert raw.frame["timestamp"].iloc[0] == pd.Timestamp("2024-01-01", tz="UTC")

    def test_time_zone_of_intraday_data(self) -> None:
        raw = read_csv(
            "datetime,close\n2024-07-01 09:30,1\n2024-07-01 10:30,2\n", timezone="America/New_York"
        )
        assert raw.frame["timestamp"].iloc[0] == pd.Timestamp("2024-07-01 13:30", tz="UTC")

    def test_bad_values_are_counted(self) -> None:
        raw = read_csv("date,close\n2024-01-01,1\n2024-01-02,abc\nnot-a-date,3\n2024-01-04,\n")
        assert raw.bad_numbers == {"close": 1}
        assert raw.bad_timestamps == 1

    @pytest.mark.parametrize("text", ["", "a,b\n1,2\n", "date,volume\n2024-01-01,3\n"])
    def test_unusable_files(self, text: str) -> None:
        with pytest.raises(DataError):
            read_csv(text)

    def test_parquet_round_trip(self) -> None:
        b = random_bars(50)
        buffer = io.BytesIO()
        b.frame.to_parquet(buffer)
        frame, _ = normalise(read_parquet(buffer.getvalue()).frame)
        assert frame_hash(frame) == frame_hash(b.frame)


class TestNormalise:
    def test_sorts_and_removes_duplicates_without_touching_prices(self) -> None:
        raw = read_csv(
            "date,close\n2024-01-03,3\n2024-01-01,1\n2024-01-01,1\n2024-01-02,2\n2024-01-02,9\n"
        )
        frame, repairs = normalise(raw.frame)
        assert frame["close"].tolist() == [1, 9, 3]
        assert repairs.exact_duplicates == 1
        assert repairs.conflicting_duplicates == 1
        assert repairs.reordered

    def test_import_report_blocks_on_conflicts_and_currency(self) -> None:
        raw = read_csv(
            "date,close,currency\n2024-01-01,1,USD\n2024-01-01,2,USD\n2024-01-02,2,EUR\n"
        )
        frame, repairs = normalise(raw.frame)
        report = assess_import(raw, repairs, make_bars([1, 2]).with_frame(frame))
        assert codes(report)["conflicting_duplicates"] == "critical"
        assert codes(report)["mixed_currencies"] == "critical"
        assert report.status == "fail"


class TestQualityChecks:
    def test_clean_data_passes(self) -> None:
        assert assess(random_bars(300)).status == "pass"

    def test_null_and_non_positive_prices_are_critical(self) -> None:
        c = np.linspace(10, 20, 100)
        c[5], c[6] = np.nan, -1
        report = codes(assess(make_bars(c)))
        assert report["null_prices"] == "critical"
        assert report["non_positive_prices"] == "critical"

    def test_inconsistent_ohlc(self) -> None:
        b = random_bars(100)
        frame = b.frame.copy()
        frame.iloc[10, frame.columns.get_loc("high")] = frame["low"].iloc[10] * 0.9
        assert codes(assess(b.with_frame(frame)))["ohlc_inconsistent"] == "critical"

    def test_missing_days(self) -> None:
        b = random_bars(100)
        report = assess(b.with_frame(b.frame.drop(b.frame.index[40:50])))
        assert codes(report)["missing_sessions"] == "warning"
        assert codes(report)["long_gap"] == "warning"
        assert report.stats["longest_gap_sessions"] == 10

    def test_unadjusted_split(self) -> None:
        b = random_bars(200, vol=0.005)
        frame = b.frame.copy()
        for col in ("open", "high", "low", "close"):
            frame.iloc[100:, frame.columns.get_loc(col)] /= 4
        stock = make_bars([1.0]).__class__(
            symbol="X", frame=frame, asset_class=AssetClass.EQUITY, price_basis=PriceBasis.RAW
        )
        report = assess(stock)
        assert codes(report)["possible_unadjusted_split"] == "critical"
        assert "extreme_returns" in codes(report)

    def test_stale_prices_volume_and_future_dates(self) -> None:
        b = random_bars(200)
        frame = b.frame.copy()
        frame.iloc[50:60, frame.columns.get_loc("close")] = frame["close"].iloc[50]
        frame["high"] = frame[["open", "high", "close"]].max(axis=1)
        frame["low"] = frame[["open", "low", "close"]].min(axis=1)
        frame.iloc[70, frame.columns.get_loc("volume")] = -5
        found = codes(assess(b.with_frame(frame), now=pd.Timestamp("2020-06-01", tz="UTC")))
        assert found["stale_prices"] == "warning"
        assert found["negative_volume"] == "critical"
        assert found["future_timestamps"] == "critical"

    def test_basis_mismatch(self) -> None:
        b = random_bars(100)
        frame = b.frame.assign(adj_close=b.frame["close"] * 0.9)
        stock = b.__class__(
            symbol="X",
            frame=frame,
            asset_class=AssetClass.EQUITY,
            price_basis=PriceBasis.TOTAL_RETURN,
        )
        assert codes(assess(stock))["basis_mismatch"] == "critical"


def test_adjusting_prices_uses_one_factor_per_bar() -> None:
    b = make_bars([100, 50], open_=[98, 49], high=[101, 52], low=[97, 48])
    adjusted = b.with_frame(b.frame.assign(adj_close=[50.0, 50.0])).adjusted()
    assert adjusted.frame["open"].tolist() == [49, 49]
    assert adjusted.price_basis is PriceBasis.TOTAL_RETURN
    with pytest.raises(DataError):
        b.adjusted()


class TestCatalog:
    def test_versions_are_immutable_and_deduplicated(self, catalog: Catalog) -> None:
        item = synthetic.generate()[0]
        first, created = catalog.register(item)
        again, created_again = catalog.register(item)
        assert created
        assert not created_again
        assert first == again
        item.bars = item.bars.head(1000)
        second, _ = catalog.register(item)
        assert second != first
        assert catalog.describe(second)["version"] == 2
        assert len(catalog.load(first)) > len(catalog.load(second)) == 1000

    def test_tampering_is_detected(self, catalog: Catalog) -> None:
        version, _ = catalog.register(synthetic.generate()[0])
        path = catalog._path(catalog.describe(version)["content_hash"])
        frame = pd.read_parquet(path)
        frame.iloc[0, 0] += 0.01
        frame.to_parquet(path)
        with pytest.raises(DataError, match="modified"):
            catalog.load(version)

    def test_metadata_required_by_the_specification(self, catalog: Catalog) -> None:
        seed(catalog)
        for d in catalog.list_datasets():
            for key in (
                "source",
                "symbol",
                "start",
                "end",
                "frequency",
                "downloaded_at",
                "timezone",
                "currency",
                "columns",
                "limitations",
            ):
                assert d[key], key

    def test_delete(self, catalog: Catalog) -> None:
        version, _ = catalog.register(synthetic.generate()[0])
        info = catalog.describe(version)
        catalog.delete_dataset(info["dataset_id"])
        assert catalog.list_datasets() == []
        assert not catalog._path(info["content_hash"]).exists()


class TestBundledData:
    def test_real_and_synthetic_are_labelled(self) -> None:
        items = load_bundled()
        assert {i.bars.origin.value for i in items if i.source.id == "synthetic"} == {"synthetic"}
        assert {i.bars.origin.value for i in items if i.source.id != "synthetic"} == {"real"}
        assert all("synthetic" in i.name.lower() for i in items if i.source.id == "synthetic")

    def test_known_published_values(self) -> None:
        by_symbol = {
            i.bars.symbol: i.bars for i in load_bundled() if i.bars.frequency is Frequency.DAY_1
        }
        # First ECB reference rate, and the day WTI settled below zero.
        assert by_symbol["EURUSD"].close["1999-01-04"].item() == 1.1789
        assert by_symbol["WTI"].close["2020-04-20"].item() == pytest.approx(-36.98)
        assert by_symbol["USDEUR"].close.iloc[0] == pytest.approx(1 / 1.1789)

    def test_negative_oil_price_fails_the_gate_only_when_included(self) -> None:
        wti = next(i.bars for i in load_bundled() if i.bars.symbol == "WTI")
        assert assess(wti).status == "fail"
        assert assess(wti.slice("2010-01-01", "2019-12-31")).status != "fail"

    def test_synthetic_universe_is_deterministic_and_coherent(self) -> None:
        a, b = synthetic.generate(), synthetic.generate()
        assert [frame_hash(x.bars.frame) for x in a] == [frame_hash(x.bars.frame) for x in b]
        daily, hourly = a[0].bars, a[-1].bars
        rebuilt = resample(hourly, Frequency.DAY_1).frame
        expected = daily.frame.loc[rebuilt.index]
        for col in ("open", "high", "low", "close"):
            np.testing.assert_allclose(rebuilt[col], expected[col])


class TestResample:
    def test_weekly_aggregation(self) -> None:
        idx = pd.bdate_range("2024-01-01", "2024-01-16", tz="UTC", name="timestamp")
        n = len(idx)
        b = make_bars(
            np.arange(1, n + 1),
            open_=np.arange(n) + 0.5,
            high=np.arange(n) + 2,
            low=np.arange(n) + 0.1,
        )
        b = b.with_frame(b.frame.set_axis(idx))
        out = resample(b, Frequency.WEEK_1).frame
        # Two complete weeks; the third one ends on a Tuesday and is dropped.
        assert [d.strftime("%Y-%m-%d") for d in out.index] == ["2024-01-05", "2024-01-12"]
        assert out["open"].tolist() == [0.5, 5.5]
        assert out["high"].tolist() == [6, 11]
        assert out["low"].tolist() == [0.1, 5.1]
        assert out["close"].tolist() == [5, 10]
        assert out["volume"].tolist() == [5000, 5000]

    def test_monthly_label_is_the_last_session(self) -> None:
        market = synthetic.generate()[0].bars
        out = resample(market, Frequency.MONTH_1)
        assert out.index[0].strftime("%Y-%m-%d") == "2010-01-29"
        assert out.periods_per_year == 12
        assert out.close.iloc[0] == market.close["2010-01-29"].item()

    def test_upsampling_is_refused(self) -> None:
        with pytest.raises(ConfigError):
            resample(random_bars(10), Frequency.HOUR_1)


def test_periods_per_year() -> None:
    assert periods_per_year(Frequency.DAY_1, AssetClass.EQUITY) == 252
    assert periods_per_year(Frequency.HOUR_1, AssetClass.CRYPTO) == 8760
    assert periods_per_year(Frequency.MONTH_1, AssetClass.CRYPTO) == 12


def test_hash_ignores_storage_details() -> None:
    f = random_bars(20).frame
    assert frame_hash(f) == frame_hash(f[f.columns[::-1]])
    changed = f.copy()
    changed.iloc[3, 0] += 1e-12 * changed.iloc[3, 0]
    changed.iloc[4, 0] = np.nextafter(changed.iloc[4, 0], np.inf)
    assert frame_hash(f) != frame_hash(changed)
