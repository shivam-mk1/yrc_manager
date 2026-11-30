from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.donations import service as donations
from yrc.modules.donations.contracts import DonationPage
from yrc.modules.donors import service
from yrc.modules.donors.contracts import (
    Category,
    DonorCreate,
    DonorDetail,
    DonorPage,
    DonorSummary,
    DonorUpdate,
)
from yrc.modules.requests.contracts import BloodGroup

router = APIRouter(prefix="/donors", tags=["Donors"])
Database = Annotated[Engine, Depends(get_engine)]
Actor = Annotated[Principal, Depends(current_principal)]


@router.get("", response_model=DonorPage)
def directory(
    actor: Actor, engine: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    name: Annotated[str | None, Query(max_length=160)] = None,
    blood_group: BloodGroup | None = None, interval_category: Category | None = None,
    contact: Annotated[str | None, Query(min_length=3, max_length=254)] = None,
):
    return service.directory(
        engine, actor, limit, offset, name, blood_group, interval_category, contact,
    )


@router.post("", response_model=DonorSummary, status_code=201)
def create(data: DonorCreate, actor: Actor, engine: Database):
    return service.create(engine, actor, data)


@router.get("/{donor_id}", response_model=DonorDetail)
def detail(donor_id: UUID, actor: Actor, engine: Database, request_id: UUID | None = None):
    return service.get(engine, actor, donor_id, request_id)


@router.patch("/{donor_id}", response_model=DonorDetail)
def update(donor_id: UUID, data: DonorUpdate, actor: Actor, engine: Database):
    return service.update(engine, actor, donor_id, data)


@router.get("/{donor_id}/donations", response_model=DonationPage)
def history(
    donor_id: UUID, actor: Actor, engine: Database, request_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return donations.donor_history(engine, actor, donor_id, request_id, limit, offset)
