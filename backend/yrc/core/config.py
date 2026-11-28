from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="YRC_", env_file=("../.env", ".env"), extra="ignore"
    )
    database_url: str
    environment: Literal["development", "test", "production"] = "development"
    session_hours: int = Field(default=12, ge=1, le=24)
    invite_hours: int = Field(default=48, ge=1, le=168)
    cors_origins: list[str] = []
    enable_api_docs: bool = False
    login_attempts: int = Field(default=5, ge=1, le=20)
    login_window_seconds: int = Field(default=900, ge=60, le=3600)
    storage_backend: Literal["local", "s3"] = "local"
    private_storage_root: str = "/tmp/yrc-private-documents"
    upload_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=25 * 1024 * 1024)
    s3_endpoint: str | None = None
    s3_bucket: str | None = None
    s3_region: str = "us-east-1"
    ocr_provider: Literal["disabled", "tesseract"] = "disabled"

    @field_validator("database_url")
    @classmethod
    def postgres_only(cls, value: str) -> str:
        PostgresDsn(value)
        if not value.startswith("postgresql+psycopg://"):
            raise ValueError("Use a postgresql+psycopg:// connection URL")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
