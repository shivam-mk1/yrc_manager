from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.tasks import service
from yrc.modules.tasks.contracts import (
    Assign,
    Assignee,
    AssigneePage,
    AssignmentTransition,
    Task,
    TaskActivityPage,
    TaskCreate,
    TaskPage,
    TaskReport,
    TaskState,
    TaskTransition,
    TaskUpdate,
)

router = APIRouter(prefix="/tasks", tags=["Operational tasks"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.post("", response_model=Task, status_code=201)
def create(data: TaskCreate, actor: Authenticated, engine: Database):
    return service.create(engine, actor, data)


@router.get("", response_model=TaskPage)
def listing(
    domain_id: UUID,
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
    status: TaskState | None = None,
):
    return service.listing(engine, actor, domain_id, limit, offset, status)


@router.get("/report", response_model=TaskReport)
def report(
    domain_id: UUID,
    actor: Authenticated,
    engine: Database,
    starts_at: AwareDatetime | None = None,
    ends_at: AwareDatetime | None = None,
):
    return service.report(engine, actor, domain_id, starts_at, ends_at)


@router.get("/{task_id}", response_model=Task)
def detail(task_id: UUID, actor: Authenticated, engine: Database):
    return service.detail(engine, actor, task_id)


@router.patch("/{task_id}", response_model=Task)
def update(task_id: UUID, data: TaskUpdate, actor: Authenticated, engine: Database):
    return service.update(engine, actor, task_id, data)


@router.post("/{task_id}/state", response_model=Task)
def state(task_id: UUID, data: TaskTransition, actor: Authenticated, engine: Database):
    return service.transition(engine, actor, task_id, data)


@router.post("/{task_id}/assignees", response_model=Assignee, status_code=201)
def assign(task_id: UUID, data: Assign, actor: Authenticated, engine: Database):
    return service.assign(engine, actor, task_id, data)


@router.get("/{task_id}/assignees", response_model=AssigneePage)
def assignees(
    task_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.assignees(engine, actor, task_id, limit, offset)


@router.patch("/{task_id}/assignees/{user_id}", response_model=Assignee)
def assignee(
    task_id: UUID, user_id: UUID, data: AssignmentTransition, actor: Authenticated, engine: Database
):
    return service.change_assignment(engine, actor, task_id, user_id, data)


@router.get("/{task_id}/history", response_model=TaskActivityPage)
def history(
    task_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.history(engine, actor, task_id, limit, offset)
