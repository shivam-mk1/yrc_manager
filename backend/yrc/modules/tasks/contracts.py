from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from yrc.modules.events.contracts import Strict

TaskState = Literal["OPEN", "IN_PROGRESS", "COMPLETED", "CANCELLED"]
AssigneeState = Literal["ASSIGNED", "ACCEPTED", "COMPLETED", "DECLINED", "CANCELLED"]


class TaskFields(Strict):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    priority: Literal["LOW", "NORMAL", "HIGH", "URGENT"] = "NORMAL"
    due_at: AwareDatetime | None = None

    @field_validator("title")
    @classmethod
    def nonblank(cls, v):
        if not v.strip():
            raise ValueError("Title required")
        return v.strip()


class TaskCreate(TaskFields):
    domain_id: UUID
    event_id: UUID | None = None


class TaskUpdate(TaskFields):
    version: int = Field(ge=1)


class Task(BaseModel):
    id: UUID
    domain_id: UUID
    event_id: UUID | None
    title: str
    description: str | None
    priority: str
    due_at: datetime | None
    status: TaskState
    version: int
    cancellation_reason: str | None
    created_by_user_id: UUID
    created_at: datetime
    updated_at: datetime


class TaskPage(BaseModel):
    items: list[Task]
    limit: int
    offset: int


class TaskTransition(Strict):
    status: TaskState
    version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)


class Assign(Strict):
    user_id: UUID
    version: int = Field(default=0, ge=0)


class AssignmentTransition(Strict):
    status: AssigneeState
    version: int = Field(ge=1)


class Assignee(BaseModel):
    task_id: UUID
    user_id: UUID
    assigned_by_user_id: UUID
    assignment_status: AssigneeState
    version: int
    assigned_at: datetime


class AssigneePage(BaseModel):
    items: list[Assignee]
    limit: int
    offset: int


class TaskActivity(BaseModel):
    id: int
    task_id: UUID
    actor_user_id: UUID
    target_user_id: UUID | None
    event_type: str
    old_status: str | None
    new_status: str | None
    version: int
    created_at: datetime


class TaskActivityPage(BaseModel):
    items: list[TaskActivity]
    limit: int
    offset: int


class TaskReport(BaseModel):
    counts: dict[str, int]
