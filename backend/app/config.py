from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ALLURE_HUB_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "Allure Hub"
    database_url: str = "sqlite+aiosqlite:///./data/db/allure-hub.db"
    storage_dir: Path = Path("./data/reports")
    admin_token: str = "dev-admin-token"
    public_url: str = ""
    file_workers: int = Field(default=2, ge=1, le=64)
    file_queue_size: int = Field(default=8, ge=0, le=1000)
    temp_max_age_seconds: int = Field(default=24 * 3600, ge=60)

    @property
    def temp_dir(self) -> Path:
        return self.storage_dir / ".tmp"


@lru_cache
def get_settings() -> Settings:
    return Settings()
