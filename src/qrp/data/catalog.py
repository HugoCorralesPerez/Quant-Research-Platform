"""Dataset catalogue: registers immutable versions and loads them back as Bars."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from qrp.core.errors import ConfigError, DataError, NotFoundError
from qrp.core.hashing import frame_hash
from qrp.core.types import AssetClass, Bars, Frequency, Origin, PriceBasis
from qrp.data.importers import RawImport, normalise
from qrp.data.quality import QualityReport, assess, assess_import
from qrp.data.sources.base import FetchedDataset, SourceInfo
from qrp.db.models import Dataset, DatasetVersion
from qrp.db.session import Database

USER_SOURCE = SourceInfo(
    id="user",
    name="User import",
    url="",
    license="Supplied by the user, who is responsible for its terms of use",
    attribution="Imported by the user",
    redistributable=False,
    frequencies=[f.value for f in Frequency],
    limitations=[],
    requires_network=False,
)


class Catalog:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.store = db.settings.store_dir

    # -- storage ---------------------------------------------------------------------------------

    def _path(self, content_hash: str) -> Path:
        return self.store / content_hash[:2] / f"{content_hash}.parquet"

    def _write(self, frame: pd.DataFrame, content_hash: str) -> None:
        path = self._path(content_hash)
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        frame.to_parquet(tmp, compression="zstd")
        tmp.replace(path)

    # -- registration ----------------------------------------------------------------------------

    def register(
        self, fetched: FetchedDataset, quality: QualityReport | None = None
    ) -> tuple[int, bool]:
        """Store a dataset. Returns the version id and whether new content was created."""
        bars = fetched.bars
        if bars.frame.empty:
            raise DataError(f"{bars.symbol}: there are no rows to store")
        content_hash = frame_hash(bars.frame)
        report = quality or assess(bars)
        self._write(bars.frame, content_hash)
        with self.db.session() as s:
            ds = s.scalar(
                select(Dataset).where(
                    Dataset.symbol == bars.symbol,
                    Dataset.frequency == bars.frequency.value,
                    Dataset.source_id == fetched.source.id,
                    Dataset.price_basis == bars.price_basis.value,
                )
            )
            if ds is None:
                ds = Dataset(
                    symbol=bars.symbol,
                    source_id=fetched.source.id,
                    frequency=bars.frequency.value,
                    price_basis=bars.price_basis.value,
                )
                s.add(ds)
            ds.name = fetched.name
            ds.source_name = fetched.source.name
            ds.source_url = fetched.source.url
            ds.license = fetched.source.license
            ds.attribution = fetched.source.attribution
            ds.asset_class = bars.asset_class.value
            ds.currency = bars.currency
            ds.timezone = fetched.timezone
            ds.origin = bars.origin.value
            ds.close_only = bars.close_only
            ds.has_volume = bars.has_volume
            ds.ppy = bars.ppy
            ds.transformation = fetched.transformation
            ds.limitations = list(fetched.limitations)
            s.flush()
            existing = s.scalar(
                select(DatasetVersion).where(
                    DatasetVersion.dataset_id == ds.id, DatasetVersion.content_hash == content_hash
                )
            )
            if existing is not None:
                return existing.id, False
            last = s.scalar(
                select(DatasetVersion.version)
                .where(DatasetVersion.dataset_id == ds.id)
                .order_by(DatasetVersion.version.desc())
            )
            version = DatasetVersion(
                dataset_id=ds.id,
                version=(last or 0) + 1,
                content_hash=content_hash,
                rows=len(bars),
                start=bars.index[0].to_pydatetime(),
                end=bars.index[-1].to_pydatetime(),
                columns=list(bars.frame.columns),
                quality=report.as_dict(),
                downloaded_at=fetched.downloaded_at,
            )
            s.add(version)
            s.flush()
            return version.id, True

    def import_raw(
        self,
        raw: RawImport,
        *,
        symbol: str,
        name: str = "",
        frequency: Frequency,
        asset_class: AssetClass,
        currency: str,
        price_basis: PriceBasis,
        timezone: str = "UTC",
        limitations: list[str] | None = None,
        source_note: str = "",
    ) -> tuple[int, QualityReport, bool]:
        symbol = symbol.strip().upper()
        if not symbol or len(symbol) > 32:
            raise ConfigError("the symbol must have between 1 and 32 characters")
        if (
            asset_class not in {AssetClass.EQUITY, AssetClass.ETF}
            and price_basis is PriceBasis.UNKNOWN
        ):
            price_basis = PriceBasis.NOT_APPLICABLE
        frame, repairs = normalise(raw.frame)
        bars = Bars(
            symbol=symbol,
            frame=frame,
            frequency=frequency,
            asset_class=asset_class,
            currency=currency.strip().upper(),
            price_basis=price_basis,
            origin=Origin.USER,
            close_only=raw.close_only,
            has_volume=raw.has_volume,
        )
        report = assess_import(raw, repairs, bars)
        fetched = FetchedDataset(
            bars,
            name or symbol,
            USER_SOURCE,
            timezone,
            downloaded_at=datetime.now(UTC),
            limitations=[
                *(limitations or []),
                *([f"Origin stated by the user: {source_note}"] if source_note else []),
            ],
        )
        version_id, created = self.register(fetched, report)
        return version_id, report, created

    # -- reads -----------------------------------------------------------------------------------

    @staticmethod
    def _describe(ds: Dataset, v: DatasetVersion) -> dict[str, Any]:
        return {
            "dataset_id": ds.id,
            "version_id": v.id,
            "version": v.version,
            "versions": len(ds.versions),
            "symbol": ds.symbol,
            "name": ds.name,
            "source_id": ds.source_id,
            "source": ds.source_name,
            "source_url": ds.source_url,
            "license": ds.license,
            "attribution": ds.attribution,
            "asset_class": ds.asset_class,
            "frequency": ds.frequency,
            "currency": ds.currency,
            "timezone": ds.timezone,
            "price_basis": ds.price_basis,
            "origin": ds.origin,
            "close_only": ds.close_only,
            "has_volume": ds.has_volume,
            "periods_per_year": Catalog._to_bars_meta(ds).periods_per_year,
            "transformation": ds.transformation,
            "limitations": ds.limitations,
            "rows": v.rows,
            "start": _iso(v.start),
            "end": _iso(v.end),
            "columns": v.columns,
            "content_hash": v.content_hash,
            "downloaded_at": _iso(v.downloaded_at),
            "quality": v.quality,
        }

    @staticmethod
    def _to_bars_meta(ds: Dataset) -> Bars:
        return Bars(
            symbol=ds.symbol,
            frame=pd.DataFrame(),
            frequency=Frequency(ds.frequency),
            asset_class=AssetClass(ds.asset_class),
            currency=ds.currency,
            price_basis=PriceBasis(ds.price_basis),
            origin=Origin(ds.origin),
            close_only=ds.close_only,
            has_volume=ds.has_volume,
            ppy=ds.ppy,
        )

    def list_datasets(self) -> list[dict[str, Any]]:
        with self.db.session() as s:
            rows = s.scalars(select(Dataset).order_by(Dataset.source_id, Dataset.symbol)).all()
            return [self._describe(ds, ds.versions[-1]) for ds in rows if ds.versions]

    def describe(self, version_id: int) -> dict[str, Any]:
        with self.db.session() as s:
            v = self._get(s, version_id)
            info = self._describe(v.dataset, v)
            info["history"] = [
                {
                    "version_id": x.id,
                    "version": x.version,
                    "rows": x.rows,
                    "start": _iso(x.start),
                    "end": _iso(x.end),
                    "content_hash": x.content_hash,
                    "downloaded_at": _iso(x.downloaded_at),
                    "status": x.quality.get("status"),
                }
                for x in v.dataset.versions
            ]
            return info

    @staticmethod
    def _get(s: Session, version_id: int) -> DatasetVersion:
        v = s.get(DatasetVersion, version_id)
        if v is None:
            raise NotFoundError(f"dataset version {version_id} does not exist")
        return v

    def load(self, version_id: int) -> Bars:
        """Load a version and verify that the file still matches its recorded hash."""
        with self.db.session() as s:
            v = self._get(s, version_id)
            meta, content_hash = self._to_bars_meta(v.dataset), v.content_hash
            info = {
                "version_id": v.id,
                "content_hash": content_hash,
                "source_id": v.dataset.source_id,
            }
            import_issues = [
                i for i in v.quality.get("issues", []) if i["code"] in _IMPORT_ONLY_ISSUES
            ]
        path = self._path(content_hash)
        if not path.exists():
            raise DataError(f"{meta.symbol}: the stored file is missing; import the dataset again")
        frame = pd.read_parquet(path)
        frame.index = pd.DatetimeIndex(frame.index).as_unit("ns")
        if frame_hash(frame) != content_hash:
            raise DataError(f"{meta.symbol}: the stored file was modified after import")
        meta.meta.update(info, import_issues=import_issues)
        return meta.with_frame(frame)

    def find(self, symbol: str, frequency: str = "1d") -> int:
        """Latest version id of a symbol."""
        for d in self.list_datasets():
            if d["symbol"] == symbol and d["frequency"] == frequency:
                return int(d["version_id"])
        raise NotFoundError(f"there is no {frequency} dataset for {symbol}")

    def delete_dataset(self, dataset_id: int) -> None:
        with self.db.session() as s:
            ds = s.get(Dataset, dataset_id)
            if ds is None:
                raise NotFoundError(f"dataset {dataset_id} does not exist")
            hashes = [v.content_hash for v in ds.versions]
            s.delete(ds)
            s.flush()
            for h in hashes:
                still_used = s.scalar(
                    select(DatasetVersion.id).where(DatasetVersion.content_hash == h)
                )
                if still_used is None:
                    self._path(h).unlink(missing_ok=True)


# Findings that can only be seen in the original file, so the stored bars no longer show them.
_IMPORT_ONLY_ISSUES = {
    "unparseable_dates",
    "format_errors",
    "conflicting_duplicates",
    "mixed_currencies",
    "currency_mismatch",
}


def _iso(value: datetime) -> str:
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()
