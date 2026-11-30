from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

EventState = Literal[
    "PLANNED", "REGISTRATION_OPEN", "REGISTRATION_CLOSED", "ONGOING", "COMPLETED", "CANCELLED"
]
RegistrationState = Literal[
    "REGISTERED", "SELECTED", "WAITLISTED", "REJECTED", "ATTENDED", "CANCELLED"
]
AllocationState = Literal["ASSIGNED", "ACCEPTED", "DECLINED", "COMPLETED", "CANCELLED"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventFields(Strict):
    title: str = Field(min_length=1, max_length=200)
    event_type: Literal["BLOOD_CAMP", "AWARENESS", "TRAINING", "OTHER"]
    description: str | None = Field(default=None, max_length=5000)
    venue: str | None = Field(default=None, max_length=500)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    registration_opens_at: AwareDatetime
    registration_closes_at: AwareDatetime
    volunteer_target: int | None = Field(default=None, ge=0, le=100000)
    donor_target: int | None = Field(default=None, ge=0, le=100000)

    @field_validator("title")
    @classmethod
    def nonblank(cls, v):
        if not v.strip():
            raise ValueError("Title required")
        return v.strip()

    @model_validator(mode="after")
    def ordered(self):
        if not (
            self.ends_at
            > self.starts_at
            >= self.registration_closes_at
            > self.registration_opens_at
        ):
            raise ValueError("Invalid event/registration interval")
        return self


class EventCreate(EventFields):
    domain_id: UUID


class EventUpdate(EventFields):
    version: int = Field(ge=1)


class Event(BaseModel):
    id: UUID
    domain_id: UUID
    title: str
    event_type: str
    description: str | None
    venue: str | None
    starts_at: datetime
    ends_at: datetime
    registration_opens_at: datetime
    registration_closes_at: datetime
    volunteer_target: int | None
    donor_target: int | None
    status: EventState
    version: int
    cancellation_reason: str | None
    created_by_user_id: UUID
    created_at: datetime
    updated_at: datetime


class EventPage(BaseModel):
    items: list[Event]
    limit: int
    offset: int


class EventTransition(Strict):
    status: EventState
    version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)


class RegistrationCreate(Strict):
    registration_type: Literal["VOLUNTEER", "DONOR"] = "VOLUNTEER"
    user_id: UUID | None = None
    donor_profile_id: UUID | None = None


class RegistrationTransition(Strict):
    status: RegistrationState
    version: int = Field(ge=1)


class Registration(BaseModel):
    id: UUID
    event_id: UUID
    registration_type: Literal["VOLUNTEER", "DONOR"]
    user_id: UUID | None
    donor_profile_id: UUID | None
    status: RegistrationState
    version: int
    registered_at: datetime
    registered_by_user_id: UUID | None


class RegistrationPage(BaseModel):
    items: list[Registration]
    limit: int
    offset: int


class AllocationCreate(Strict):
    registration_id: UUID
    responsibility: str = Field(min_length=1, max_length=150)
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @field_validator("responsibility")
    @classmethod
    def nonblank(cls, v):
        if not v.strip():
            raise ValueError("Responsibility required")
        return v.strip()

    @model_validator(mode="after")
    def ordered(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("End must follow start")
        return self


class AllocationTransition(Strict):
    status: AllocationState
    version: int = Field(ge=1)


class Allocation(BaseModel):
    id: UUID
    event_id: UUID
    registration_id: UUID
    user_id: UUID
    responsibility: str
    starts_at: datetime
    ends_at: datetime
    status: AllocationState
    assigned_by_user_id: UUID
    version: int
    created_at: datetime


class AllocationPage(BaseModel):
    items: list[Allocation]
    limit: int
    offset: int


class EventActivity(BaseModel):
    id: int
    event_id: UUID
    actor_user_id: UUID
    subject_type: str
    subject_id: UUID
    event_type: str
    old_status: str | None
    new_status: str | None
    version: int
    created_at: datetime


class EventActivityPage(BaseModel):
    items: list[EventActivity]
    limit: int
    offset: int


class EventReport(BaseModel):
    registrations: dict[str, int]
    allocations: dict[str, int]
    tasks: dict[str, int]
