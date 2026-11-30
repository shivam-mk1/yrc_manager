from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

BackupState = Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "RETIRING", "RETIRED"]
RestoreState = Literal[
    "REQUESTED",
    "APPROVED",
    "PRE_BACKUP",
    "RUNNING",
    "STAGED",
    "SUCCEEDED",
    "FAILED",
    "REJECTED",
    "BLOCKED",
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BackupRequest(Strict):
    idempotency_key: UUID


class RestoreRequest(Strict):
    idempotency_key: UUID
    backup_run_id: UUID
    reason: str = Field(min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def meaningful(cls, v):
        if len(v.strip()) < 8:
            raise ValueError("Meaningful reason required")
        return v.strip()


class RestoreDecision(Strict):
    decision: Literal["APPROVE", "REJECT"]
    version: int = Field(ge=1)
    reason: str = Field(min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def meaningful(cls, v):
        if len(v.strip()) < 8:
            raise ValueError("Meaningful reason required")
        return v.strip()


class Backup(BaseModel):
    id: UUID
    backup_type: Literal["SCHEDULED", "MANUAL", "PRE_RESTORE"]
    status: BackupState
    version: int
    is_legacy: bool
    queued_at: datetime | None
    started_at: datetime
    completed_at: datetime | None
    triggered_by_user_id: UUID | None
    checksum_sha256: str | None
    size_bytes: int | None
    storage_backend: Literal["local", "s3"] | None
    encryption_algorithm: str | None
    encryption_key_id: str | None
    verified_at: datetime | None
    source_revision: str | None
    attempt_count: int
    max_attempts: int
    next_attempt_at: datetime
    safe_error_code: str | None
    retired_at: datetime | None


class BackupPage(BaseModel):
    items: list[Backup]
    limit: int
    offset: int


class Restore(BaseModel):
    id: UUID
    backup_run_id: UUID
    initiated_by_user_id: UUID
    approved_by_user_id: UUID | None
    status: RestoreState
    reason: str
    approval_reason: str | None
    approved_at: datetime | None
    pre_backup_run_id: UUID | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    version: int
    is_legacy: bool
    source_revision: str | None
    validated_revision: str | None
    staging_checks: dict[str, int] | None
    staging_verified_at: datetime | None
    safe_error_code: str | None


class RestorePage(BaseModel):
    items: list[Restore]
    limit: int
    offset: int


class BackupActivity(BaseModel):
    id: int
    backup_run_id: UUID
    actor_user_id: UUID | None
    event_type: str
    old_status: str | None
    new_status: str
    version: int
    safe_error_code: str | None
    created_at: datetime


class BackupHistoryPage(BaseModel):
    items: list[BackupActivity]
    limit: int
    offset: int


class RestoreActivity(BaseModel):
    id: int
    restore_id: UUID
    actor_user_id: UUID | None
    event_type: str
    old_status: str | None
    new_status: str
    version: int
    safe_error_code: str | None
    created_at: datetime


class RestoreHistoryPage(BaseModel):
    items: list[RestoreActivity]
    limit: int
    offset: int


class WorkerHealth(BaseModel):
    state: str
    last_seen_at: datetime | None
    safe_error_code: str | None
