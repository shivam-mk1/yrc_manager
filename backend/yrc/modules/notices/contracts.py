from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

NoticeState = Literal[
    "LEGACY", "DRAFT", "SCHEDULED", "PUBLISHED", "EXPIRED", "WITHDRAWN", "ARCHIVED"
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Audience(Strict):
    all_active: bool = False
    include_filter_members: bool = True
    domain_ids: list[UUID] = Field(default_factory=list, max_length=50)
    role_ids: list[int] = Field(default_factory=list, max_length=5)
    user_ids: list[UUID] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def valid_targeting(self):
        if any(len(v) != len(set(v)) for v in [self.domain_ids, self.role_ids, self.user_ids]):
            raise ValueError("Audience IDs must be unique")
        if self.all_active and (
            self.domain_ids or self.role_ids or self.user_ids or not self.include_filter_members
        ):
            raise ValueError("All-active cannot combine targeting filters")
        if not self.include_filter_members and (
            not self.user_ids or self.domain_ids or self.role_ids
        ):
            raise ValueError("Selected-only requires only selected user IDs")
        return self


class NoticeFields(Strict):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    expires_at: AwareDatetime | None = None
    requires_ack: bool = False
    is_pinned: bool = False

    @field_validator("title", "body")
    @classmethod
    def nonblank(cls, v):
        if not v.strip():
            raise ValueError("Nonblank content required")
        return v.strip()


class NoticeCreate(NoticeFields):
    domain_id: UUID | None = None
    audience: Audience = Field(default_factory=Audience)


class NoticeUpdate(NoticeFields):
    version: int = Field(ge=1)
    audience: Audience | None = None


class Version(Strict):
    version: int = Field(ge=1)


class Schedule(Version):
    publish_at: AwareDatetime


class Pin(Version):
    is_pinned: bool


class StateChange(Version):
    state: Literal["WITHDRAWN", "ARCHIVED"]
    reason: str | None = Field(default=None, max_length=500)


class Notice(BaseModel):
    scheduled_by_user_id: UUID | None
    publish_attempt_count: int
    publish_blocked: bool
    next_publish_attempt_at: datetime
    last_publish_error: str | None
    id: UUID
    domain_id: UUID | None
    title: str
    body: str
    state: NoticeState
    version: int
    is_legacy: bool
    is_pinned: bool
    requires_ack: bool
    attachment_file_id: UUID | None
    published_at: datetime | None
    publish_at: datetime | None
    expires_at: datetime | None
    created_by_user_id: UUID
    created_at: datetime
    updated_at: datetime | None


class NoticePage(BaseModel):
    items: list[Notice]
    limit: int
    offset: int


class Recipient(BaseModel):
    user_id: UUID
    role_snapshot: str
    requires_ack_snapshot: bool
    snapshot_origin: Literal["PUBLICATION", "LEGACY_CURRENT_ACCESS"]
    snapshotted_at: datetime
    acknowledged_at: datetime | None


class RecipientPage(BaseModel):
    items: list[Recipient]
    recipient_count: int
    acknowledged_count: int
    outstanding_count: int
    limit: int
    offset: int


class AckInput(Strict):
    pass


class Acknowledgement(BaseModel):
    notice_id: UUID
    user_id: UUID
    acknowledged_at: datetime


class History(BaseModel):
    id: int
    notice_id: UUID
    actor_user_id: UUID | None
    event_type: str
    old_state: str | None
    new_state: str
    version: int
    changed_fields: list[str]
    previous_attachment_id: UUID | None
    attachment_id: UUID | None
    previous_publish_at: datetime | None
    publish_at: datetime | None
    created_at: datetime


class HistoryPage(BaseModel):
    items: list[History]
    limit: int
    offset: int


class Attachment(BaseModel):
    id: UUID
    mime_type: str
    size_bytes: int
    sha256: str
