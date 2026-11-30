from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import require
from yrc.modules.access.policy import Principal
from yrc.modules.audit import service
from yrc.modules.audit.contracts import AuditPage

router = APIRouter(prefix="/audit", tags=["Audit"])


@router.get("", response_model=AuditPage)
def audit(
    actor: Annotated[Principal, Depends(require("audit.view"))],
    engine: Annotated[Engine, Depends(get_engine)],
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    actor_id: UUID | None = None,
    action: Annotated[str | None, Query(max_length=80)] = None,
    entity_type: Annotated[str | None, Query(max_length=80)] = None,
    entity_id: UUID | None = None,
    starts_at: AwareDatetime | None = None,
    ends_at: AwareDatetime | None = None,
):
    return service.listing(
        engine,
        actor,
        limit,
        before_id,
        actor_id,
        action,
        entity_type,
        entity_id,
        starts_at,
        ends_at,
    )
