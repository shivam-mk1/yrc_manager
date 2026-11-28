from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ParticipationStatus = Literal[
    "NOTIFIED", "ACKNOWLEDGED", "WORKING", "DONOR_FOUND", "UNAVAILABLE", "DONE", "WITHDRAWN",
]
ReportedStatus = Literal["ACKNOWLEDGED", "WORKING", "DONOR_FOUND", "UNAVAILABLE", "WITHDRAWN"]
ActivityType = Literal[
    "LEGACY_SNAPSHOT", "TAGGED", "TAG_REMOVED", "JOINED", "ACKNOWLEDGED", "DECLINED",
    "WORK_STARTED", "DONOR_FOUND", "WITHDRAWN",
]


class TagCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    volunteer_user_id: UUID
    expected_tag_version: int = Field(default=0, ge=0)


class JoinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ParticipationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ReportedStatus
    version: int = Field(ge=1)


class Participation(BaseModel):
    id: UUID
    request_id: UUID
    volunteer_user_id: UUID
    participation_source: Literal["TAGGED", "SELF_JOINED"]
    participation_status: ParticipationStatus
    tagged_by_user_id: UUID | None
    tag_active: bool
    current_tagged_by_user_id: UUID | None
    tag_assigned_at: datetime | None
    tag_removed_at: datetime | None
    tag_removed_by_user_id: UUID | None
    tag_version: int
    version: int
    created_at: datetime
    updated_at: datetime


class ParticipantPage(BaseModel):
    items: list[Participation]
    limit: int
    offset: int


class Activity(BaseModel):
    id: int
    request_id: UUID
    actor_user_id: UUID | None
    participant_id: UUID
    participant_user_id: UUID
    event_type: ActivityType
    old_status: ParticipationStatus | None
    new_status: ParticipationStatus
    tag_version: int
    created_at: datetime


class ActivityPage(BaseModel):
    items: list[Activity]
    next_before_id: int | None
