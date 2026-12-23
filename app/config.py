from __future__ import annotations

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 8000
    download_dir: Path = Path("./downloads")
    file_ttl_minutes: int = 30
    max_concurrent_downloads: int = 3
    max_filesize_mb: int = 2000
    max_duration_min: int = 180
    rate_limit_info_per_min: int = 10
    rate_limit_download_per_min: int = 3
    cookies_file: str = ""
    proxy: str = ""
    access_password: str = ""

    @field_validator("cookies_file", "proxy", "access_password", mode="before")
    @classmethod
    def strip_optional_strings(cls, v: object) -> str:
        if v is None:
            return ""
        # ACCESS_PASSWORD is compared byte-for-byte; do not trim it. Other
        # optional connection settings are normalized for convenience.
        text = str(v)
        if text.lstrip().startswith("#"):
            return ""
        return text.strip()

    @property
    def max_filesize_bytes(self) -> int:
        return self.max_filesize_mb * 1024 * 1024

    @property
    def max_duration_seconds(self) -> int:
        return self.max_duration_min * 60

    @property
    def resolved_download_dir(self) -> Path:
        return self.download_dir.resolve()


settings = Settings()
