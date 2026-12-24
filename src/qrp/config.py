"""Runtime settings. Every value can be overridden with a QRP_* environment variable."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="QRP_", env_file=".env", extra="ignore")

    data_dir: Path = REPO_ROOT / "data"
    host: str = "127.0.0.1"
    port: int = 8000
    allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
    max_upload_mb: int = 50
    sandbox_timeout_s: float = 20.0
    network_enabled: bool = True

    @property
    def store_dir(self) -> Path:
        return self.data_dir / "store"

    @property
    def bundled_dir(self) -> Path:
        return REPO_ROOT / "data" / "bundled"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.data_dir / 'db' / 'qrp.sqlite'}"

    def ensure_dirs(self) -> None:
        for path in (self.store_dir, self.data_dir / "db", self.reports_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
