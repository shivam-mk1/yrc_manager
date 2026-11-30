from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.volunteers import service
from yrc.modules.volunteers.contracts import (
    AssignmentPage,
    Member,
    MemberPage,
    MembershipUpdate,
    Window,
    WindowCreate,
    WindowPage,
    WindowUpdate,
)

router = APIRouter(tags=["Volunteers"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.get("/volunteers", response_model=MemberPage)
def members(
    actor: Authenticated,
    engine: Database,
    domain_id: UUID,
    search: Annotated[str, Query(max_length=100)] = "",
    is_active: bool | None = None,
    membership_active: bool | None = None,
    limit: Limit = 25,
    offset: Offset = 0,
):
    return service.listing(
        engine, actor, domain_id, search, is_active, membership_active, limit, offset
    )


@router.get("/volunteers/{user_id}", response_model=Member)
def member(user_id: UUID, domain_id: UUID, actor: Authenticated, engine: Database):
    return service.detail(engine, actor, domain_id, user_id)


@router.put("/volunteers/{user_id}/memberships/{domain_id}", response_model=Member)
def membership(
    user_id: UUID, domain_id: UUID, data: MembershipUpdate, actor: Authenticated, engine: Database
):
    return service.membership(engine, actor, domain_id, user_id, data)


@router.get("/me/availability", response_model=WindowPage)
def own_windows(actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0):
    return service.windows(engine, actor, limit, offset)


@router.post("/me/availability", response_model=Window, status_code=201)
def create_window(data: WindowCreate, actor: Authenticated, engine: Database):
    return service.save_window(engine, actor, data)


@router.patch("/me/availability/{window_id}", response_model=Window)
def update_window(window_id: UUID, data: WindowUpdate, actor: Authenticated, engine: Database):
    return service.save_window(engine, actor, data, window_id)


@router.get("/volunteers/{user_id}/availability", response_model=WindowPage)
def windows(
    user_id: UUID,
    domain_id: UUID,
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
):
    return service.windows(engine, actor, limit, offset, user_id, domain_id)


@router.get("/me/assignments", response_model=AssignmentPage)
def assignments(
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
    starts_at: AwareDatetime | None = None,
    ends_at: AwareDatetime | None = None,
):
    return service.assignments(engine, actor, limit, offset, starts_at, ends_at)
