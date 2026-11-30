from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MembershipUpdate(Strict):
    is_active: bool
    version: int = Field(ge=0)


class Member(BaseModel):
    id: UUID
    full_name: str
    role: str
    is_active: bool
    membership_active: bool
    membership_version: int
    request_assignments: int
    task_assignments: int


class MemberPage(BaseModel):
    items: list[Member]
    active_count: int
    inactive_count: int
    limit: int
    offset: int


class WindowCreate(Strict):
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    status: Literal["AVAILABLE", "UNAVAILABLE"] = "AVAILABLE"

    @model_validator(mode="after")
    def ordered(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("End must follow start")
        return self


class WindowUpdate(Strict):
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    status: Literal["AVAILABLE", "UNAVAILABLE", "CANCELLED"]
    version: int = Field(ge=1)

    @model_validator(mode="after")
    def ordered(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("End must follow start")
        return self


class Window(BaseModel):
    id: UUID
    starts_at: datetime
    ends_at: datetime
    status: Literal["AVAILABLE", "UNAVAILABLE", "CANCELLED"]
    version: int
    created_at: datetime
    updated_at: datetime


class WindowPage(BaseModel):
    items: list[Window]
    limit: int
    offset: int


class Assignment(BaseModel):
    source: str
    id: UUID
    title: str
    status: str
    starts_at: datetime | None
    ends_at: datetime | None


class AssignmentPage(BaseModel):
    items: list[Assignment]
    limit: int
    offset: int
