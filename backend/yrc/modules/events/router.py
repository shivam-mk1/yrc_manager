from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.events import service
from yrc.modules.events.contracts import (
    Allocation,
    AllocationCreate,
    AllocationPage,
    AllocationTransition,
    Event,
    EventActivityPage,
    EventCreate,
    EventPage,
    EventReport,
    EventState,
    EventTransition,
    EventUpdate,
    Registration,
    RegistrationCreate,
    RegistrationPage,
    RegistrationTransition,
)

router = APIRouter(prefix="/events", tags=["Events and camps"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.post("", response_model=Event, status_code=201)
def create(data: EventCreate, actor: Authenticated, engine: Database):
    return service.create(engine, actor, data)


@router.get("", response_model=EventPage)
def listing(
    domain_id: UUID,
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
    status: EventState | None = None,
    starts_at: AwareDatetime | None = None,
    ends_at: AwareDatetime | None = None,
):
    return service.listing(engine, actor, domain_id, limit, offset, status, starts_at, ends_at)


@router.get("/{event_id}", response_model=Event)
def detail(event_id: UUID, actor: Authenticated, engine: Database):
    return service.detail(engine, actor, event_id)


@router.patch("/{event_id}", response_model=Event)
def update(event_id: UUID, data: EventUpdate, actor: Authenticated, engine: Database):
    return service.update(engine, actor, event_id, data)


@router.post("/{event_id}/state", response_model=Event)
def state(event_id: UUID, data: EventTransition, actor: Authenticated, engine: Database):
    return service.transition(engine, actor, event_id, data)


@router.post("/{event_id}/registrations", response_model=Registration, status_code=201)
def register(event_id: UUID, data: RegistrationCreate, actor: Authenticated, engine: Database):
    return service.register(engine, actor, event_id, data)


@router.get("/{event_id}/registrations", response_model=RegistrationPage)
def registrations(
    event_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.registrations(engine, actor, event_id, limit, offset)


@router.patch("/{event_id}/registrations/{registration_id}", response_model=Registration)
def registration(
    event_id: UUID,
    registration_id: UUID,
    data: RegistrationTransition,
    actor: Authenticated,
    engine: Database,
):
    return service.change_registration(engine, actor, event_id, registration_id, data)


@router.post("/{event_id}/allocations", response_model=Allocation, status_code=201)
def allocate(event_id: UUID, data: AllocationCreate, actor: Authenticated, engine: Database):
    return service.allocate(engine, actor, event_id, data)


@router.get("/{event_id}/allocations", response_model=AllocationPage)
def allocations(
    event_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.allocations(engine, actor, event_id, limit, offset)


@router.patch("/{event_id}/allocations/{allocation_id}", response_model=Allocation)
def allocation(
    event_id: UUID,
    allocation_id: UUID,
    data: AllocationTransition,
    actor: Authenticated,
    engine: Database,
):
    return service.change_allocation(engine, actor, event_id, allocation_id, data)


@router.get("/{event_id}/history", response_model=EventActivityPage)
def history(
    event_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.history(engine, actor, event_id, limit, offset)


@router.get("/{event_id}/report", response_model=EventReport)
def report(event_id: UUID, actor: Authenticated, engine: Database):
    return service.report(engine, actor, event_id)
