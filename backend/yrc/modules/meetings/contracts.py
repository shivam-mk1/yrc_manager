from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

MeetingState = Literal["DRAFT", "SCHEDULED", "COMPLETED", "CANCELLED"]
AttendanceState = Literal["PRESENT", "ABSENT", "EXCUSED", "LATE"]
AbsenceState = Literal["REQUESTED", "APPROVED", "REJECTED", "WITHDRAWN"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Audience(Strict):
    include_domain_members: bool = True
    domain_ids: list[UUID] = Field(default_factory=list, max_length=50)
    role_ids: list[int] = Field(default_factory=list, max_length=5)
    user_ids: list[UUID] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def unique(self):
        if any(len(v) != len(set(v)) for v in [self.domain_ids, self.role_ids, self.user_ids]):
            raise ValueError("Audience IDs must be unique")
        if not self.include_domain_members and (
            not self.user_ids or self.role_ids or self.domain_ids
        ):
            raise ValueError("Selected-only audience requires only selected users")
        return self


class MeetingFields(Strict):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    meeting_mode: Literal["ONLINE", "OFFLINE"]
    meeting_url: HttpUrl | None = None
    venue: str | None = Field(default=None, max_length=500)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    is_mandatory: bool = False

    @field_validator("title")
    @classmethod
    def title_required(cls, v):
        if not v.strip():
            raise ValueError("Title required")
        return v.strip()

    @model_validator(mode="after")
    def valid_mode(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("End must follow start")
        if (
            self.meeting_mode == "ONLINE"
            and self.meeting_url is None
            or self.meeting_mode == "OFFLINE"
            and not (self.venue or "").strip()
        ):
            raise ValueError("Meeting mode location required")
        if self.meeting_mode == "OFFLINE":
            self.meeting_url = None
        return self


class MeetingCreate(MeetingFields):
    domain_id: UUID
    audience: Audience = Field(default_factory=Audience)


class MeetingUpdate(MeetingFields):
    version: int = Field(ge=1)
    audience: Audience | None = None
    reason: str | None = Field(default=None, max_length=500)


class MeetingTransition(Strict):
    status: MeetingState
    version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)


class Meeting(BaseModel):
    id: UUID
    domain_id: UUID
    title: str
    description: str | None
    meeting_mode: Literal["ONLINE", "OFFLINE"]
    meeting_url: str | None
    venue: str | None
    starts_at: datetime
    ends_at: datetime
    is_mandatory: bool
    status: MeetingState
    version: int
    cancellation_reason: str | None
    created_by_user_id: UUID
    created_at: datetime
    updated_at: datetime | None


class MeetingPage(BaseModel):
    items: list[Meeting]
    limit: int
    offset: int


class Recipient(BaseModel):
    user_id: UUID
    role_snapshot: str
    is_mandatory_snapshot: bool
    snapshotted_at: datetime


class RecipientPage(BaseModel):
    items: list[Recipient]
    limit: int
    offset: int


class MarkAttendance(Strict):
    attendance_status: AttendanceState
    version: int = Field(default=0, ge=0)
    reason: str | None = Field(default=None, max_length=500)


class Attendance(BaseModel):
    id: UUID
    meeting_id: UUID
    user_id: UUID
    attendance_status: AttendanceState
    marked_by_user_id: UUID | None
    marked_at: datetime
    version: int


class AttendancePage(BaseModel):
    items: list[Attendance]
    limit: int
    offset: int


class AbsenceCreate(Strict):
    reason: str = Field(min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def meaningful(cls, v):
        if len(v.strip()) < 8:
            raise ValueError("Meaningful reason required")
        return v.strip()


class AbsenceTransition(Strict):
    status: Literal["APPROVED", "REJECTED", "WITHDRAWN"]
    version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)


class Absence(BaseModel):
    id: UUID
    meeting_id: UUID
    user_id: UUID
    reason: str
    status: AbsenceState
    version: int
    created_at: datetime
    decided_by_user_id: UUID | None
    decided_at: datetime | None
    decision_reason: str | None


class AbsencePage(BaseModel):
    items: list[Absence]
    limit: int
    offset: int


class Activity(BaseModel):
    change_reason: str | None
    changed_fields: list[str]
    previous_starts_at: datetime | None
    previous_ends_at: datetime | None
    starts_at: datetime
    ends_at: datetime
    id: int
    meeting_id: UUID
    actor_user_id: UUID
    event_type: str
    old_status: str | None
    new_status: str | None
    version: int
    created_at: datetime


class ActivityPage(BaseModel):
    items: list[Activity]
    limit: int
    offset: int


class MeetingReport(BaseModel):
    recipients: int
    mandatory: int
    attendance: dict[str, int]
    absence_requests: dict[str, int]


class AttendanceHistory(BaseModel):
    id: int
    attendance_id: UUID
    actor_user_id: UUID
    old_status: str | None
    new_status: AttendanceState
    correction_reason: str | None
    version: int
    created_at: datetime


class AttendanceHistoryPage(BaseModel):
    items: list[AttendanceHistory]
    limit: int
    offset: int


class AbsenceHistory(BaseModel):
    id: int
    request_id: UUID
    actor_user_id: UUID
    old_status: str | None
    new_status: AbsenceState
    version: int
    created_at: datetime


class AbsenceHistoryPage(BaseModel):
    items: list[AbsenceHistory]
    limit: int
    offset: int
