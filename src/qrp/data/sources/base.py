"""Contract shared by every data source."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from qrp.config import get_settings
from qrp.core.errors import DataError
from qrp.core.types import Bars


@dataclass(frozen=True)
class SourceInfo:
    """What a user needs to know before relying on a source."""

    id: str
    name: str
    url: str
    license: str
    attribution: str
    redistributable: bool
    frequencies: list[str]
    limitations: list[str]
    requires_network: bool = True


@dataclass
class FetchedDataset:
    """Bars plus everything the catalogue records about where they came from."""

    bars: Bars
    name: str
    source: SourceInfo
    timezone: str
    downloaded_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    limitations: list[str] = field(default_factory=list)
    transformation: str | None = None


def http_get(url: str, params: dict[str, str | int] | None = None) -> httpx.Response:
    if not get_settings().network_enabled:
        raise DataError("network access is disabled (QRP_NETWORK_ENABLED=false)")
    try:
        response = httpx.get(
            url,
            params=params,
            timeout=30,
            follow_redirects=True,
            headers={"User-Agent": "quant-research-platform"},
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise DataError(f"the download from {httpx.URL(url).host} failed: {exc}") from exc
    return response
