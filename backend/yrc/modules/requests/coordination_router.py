from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.requests import coordination_service as service
from yrc.modules.requests.coordination_contracts import (
    ActivityPage,
    JoinRequest,
    ParticipantPage,
    Participation,
    ParticipationUpdate,
    TagCreate,
)

router = APIRouter(prefix="/requests", tags=["Request volunteer coordination"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]


@router.post("/{request_id}/tags", response_model=Participation, status_code=201)
def tag(request_id: UUID, data: TagCreate, actor: Authenticated, engine: Database):
    return service.tag(engine, actor, request_id, data.volunteer_user_id, data.expected_tag_version)


@router.delete("/{request_id}/tags/{volunteer_user_id}", status_code=204)
def untag(
    request_id: UUID, volunteer_user_id: UUID, actor: Authenticated, engine: Database,
    tag_version: Annotated[int, Query(ge=1)],
):
    service.remove_tag(engine, actor, request_id, volunteer_user_id, tag_version)
    return Response(status_code=204)


@router.get("/{request_id}/participants", response_model=ParticipantPage)
def participants(
    request_id: UUID, actor: Authenticated, engine: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0, active_tags_only: bool = False,
):
    return service.participants(engine, actor, request_id, limit, offset, active_tags_only)


@router.post("/{request_id}/participation", response_model=Participation, status_code=201)
def join(request_id: UUID, data: JoinRequest, actor: Authenticated, engine: Database):
    return service.join(engine, actor, request_id)


@router.get("/{request_id}/participation", response_model=Participation)
def own(request_id: UUID, actor: Authenticated, engine: Database):
    return service.own(engine, actor, request_id)


@router.patch("/{request_id}/participation", response_model=Participation)
def update(request_id: UUID, data: ParticipationUpdate, actor: Authenticated, engine: Database):
    return service.update_own(engine, actor, request_id, data)


@router.get("/{request_id}/activity", response_model=ActivityPage)
def activity(
    request_id: UUID, actor: Authenticated, engine: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    before_id: Annotated[int | None, Query(ge=1)] = None,
):
    return service.activity(engine, actor, request_id, limit, before_id)
