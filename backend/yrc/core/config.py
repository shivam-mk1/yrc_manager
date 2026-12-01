from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="YRC_", env_file=("../.env", ".env"), extra="ignore", hide_input_in_errors=True
    )
    database_url: str = Field(repr=False)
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
    notice_publish_max_attempts: int = Field(default=5, ge=1, le=20)
    push_provider: Literal["disabled", "fcm"] = "disabled"
    fcm_credentials_file: str | None = None
    fcm_project_id: str | None = None
    push_lease_seconds: int = Field(default=60, ge=30, le=600)
    push_max_attempts: int = Field(default=5, ge=1, le=20)
    push_max_devices: int = Field(default=10, ge=1, le=100)
    device_registration_limit: int = Field(default=20, ge=1, le=100)

    public_media_backend: Literal["disabled", "cloudinary"] = "disabled"
    cloudinary_folder_mode: Literal["dynamic", "fixed"] = "dynamic"
    cloudinary_cloud_name: str = Field(default="", validation_alias="CLOUDINARY_CLOUD_NAME")
    cloudinary_api_key: SecretStr = Field(default="", validation_alias="CLOUDINARY_API_KEY")
    cloudinary_api_secret: SecretStr = Field(default="", validation_alias="CLOUDINARY_API_SECRET")
    public_image_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=25 * 1024 * 1024)
    requisition_pdf_max_pages: int = Field(default=10, ge=1, le=10)
    requisition_render_dpi: int = Field(default=200, ge=72, le=300)
    public_image_max_pixels: int = Field(default=16_000_000, ge=1, le=16_000_000)
    public_image_max_dimension: int = Field(default=10000, ge=1, le=10000)
    requisition_render_max_bytes: int = Field(
        default=50 * 1024 * 1024, ge=1024, le=250 * 1024 * 1024
    )

    @model_validator(mode="after")
    def public_media_configuration(self):
        if self.public_media_backend == "cloudinary":
            import re

            if (
                not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", self.cloudinary_cloud_name)
                or not self.cloudinary_api_key.get_secret_value().strip()
                or not self.cloudinary_api_secret.get_secret_value().strip()
            ):
                raise ValueError("Cloudinary enabled but server credentials are incomplete")
        return self

    report_max_range_days: int = Field(default=366, ge=1, le=3650)
    report_export_limit: int = Field(default=5000, ge=1, le=10000)
    backup_enabled: bool = False
    backup_source_database_url: SecretStr | None = None
    backup_encryption_key: SecretStr | None = None
    backup_encryption_key_id: str = Field(default="primary", pattern=r"^[A-Za-z0-9_-]{1,64}$")
    backup_storage_backend: Literal["local", "s3"] = "local"
    backup_private_storage_root: str = "/tmp/yrc-private-backups"
    backup_work_root: str = "/tmp/yrc-backup-work"
    backup_s3_bucket: str | None = None
    backup_s3_endpoint: str | None = None
    backup_s3_region: str = "us-east-1"
    backup_schema: str = Field(default="public", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    restore_staging_database_url: SecretStr | None = None
    backup_lease_seconds: int = Field(default=300, ge=30, le=3600)
    backup_timeout_seconds: int = Field(default=300, ge=5, le=3600)
    backup_max_bytes: int = Field(default=512 * 1024 * 1024, ge=1024, le=10 * 1024**3)
    backup_max_attempts: int = Field(default=3, ge=1, le=10)
    backup_schedule_hours: int | None = Field(default=None, ge=1, le=8784)
    backup_retention_days: int | None = Field(default=None, ge=1, le=36500)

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
