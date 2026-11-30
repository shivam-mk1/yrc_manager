from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.reports import service
from yrc.modules.reports.contracts import ContributionPage, Overview

router = APIRouter(prefix="/reports", tags=["Scoped operational reports"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]


@router.get("/overview", response_model=Overview)
def overview(
    starts_at: AwareDatetime,
    ends_at: AwareDatetime,
    actor: Authenticated,
    engine: Database,
    domain_id: UUID | None = None,
):
    return service.overview(engine, actor, domain_id, starts_at, ends_at)


@router.get("/volunteer-contributions", response_model=ContributionPage)
def contributions(
    starts_at: AwareDatetime,
    ends_at: AwareDatetime,
    actor: Authenticated,
    engine: Database,
    domain_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return service.contributions(engine, actor, domain_id, starts_at, ends_at, limit, offset)


@router.get(
    "/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def export(
    starts_at: AwareDatetime,
    ends_at: AwareDatetime,
    actor: Authenticated,
    engine: Database,
    domain_id: UUID | None = None,
):
    return Response(
        service.export(engine, actor, domain_id, starts_at, ends_at),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="operational-records.csv"'},
    )
