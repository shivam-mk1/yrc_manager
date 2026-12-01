from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine, text

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import require
from yrc.modules.access.policy import Principal
from yrc.modules.files.storage import Storage, get_storage
from yrc.modules.public_media.provider import PublicMedia, get_public_media
from yrc.modules.requests import service
from yrc.modules.requests.contracts import (
    BloodGroup,
    Details,
    RequestCreate,
    RequestPage,
    RequestStatus,
    Summary,
)

router = APIRouter(prefix="/requests", tags=["Blood requests"])
Database = Annotated[Engine, Depends(get_engine)]
Viewer = Annotated[Principal, Depends(require("request.view"))]


@router.post("", response_model=Details, status_code=201)
def create_request(
    data: RequestCreate,
    engine: Database,
    storage: Annotated[Storage, Depends(get_storage)],
    actor: Annotated[Principal, Depends(require("request.create"))],
    public_media: Annotated[PublicMedia | None, Depends(get_public_media)],
):
    return service.create(engine, storage, actor, data, public_media)


@router.get("", response_model=RequestPage)
def list_requests(
    actor: Viewer,
    engine: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    blood_group: BloodGroup | None = None,
    status: RequestStatus | None = None,
    hospital: Annotated[str | None, Query(max_length=200)] = None,
):
    with engine.connect() as conn:
        rows = (
            conn.execute(
                text("""
            SELECT id,request_code,domain_id,required_blood_group,component_type,units_required,
                hospital_name,required_by,status,created_at FROM blood_requests
            WHERE (CAST(:group AS text) IS NULL OR required_blood_group=:group)
              AND (CAST(:status AS text) IS NULL OR status=:status)
              AND (CAST(:hospital AS text) IS NULL OR hospital_name ILIKE :hospital)
            ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset
        """),
                {
                    "group": blood_group,
                    "status": status,
                    "hospital": f"%{hospital}%" if hospital is not None else None,
                    "limit": limit,
                    "offset": offset,
                },
            )
            .mappings()
            .all()
        )
        return RequestPage(items=[Summary(**row) for row in rows], limit=limit, offset=offset)


@router.get("/{request_id}", response_model=Details, response_model_exclude_none=True)
def request_details(request_id: UUID, actor: Viewer, engine: Database):
    return service.details(engine, actor, request_id)


@router.get("/{request_id}/history")
def history(request_id: UUID, actor: Viewer, engine: Database):
    with engine.connect() as conn:
        service.get_row(conn, request_id)
        rows = (
            conn.execute(
                text("""
            SELECT old_status,new_status,changed_at FROM request_status_history
            WHERE request_id=:id ORDER BY changed_at,id
        """),
                {"id": request_id},
            )
            .mappings()
            .all()
        )
    return {"items": [dict(row) for row in rows]}
