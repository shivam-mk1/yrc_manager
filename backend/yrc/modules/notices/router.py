from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import Engine

from yrc.core.config import Settings, get_settings
from yrc.core.db import get_engine
from yrc.core.errors import ServiceError
from yrc.modules.access.dependencies import current_principal, require
from yrc.modules.access.policy import Principal
from yrc.modules.files.storage import Storage, get_storage
from yrc.modules.notices import files, service
from yrc.modules.notices.contracts import (
    AckInput,
    Acknowledgement,
    Attachment,
    Audience,
    HistoryPage,
    Notice,
    NoticeCreate,
    NoticePage,
    NoticeState,
    NoticeUpdate,
    Pin,
    RecipientPage,
    Schedule,
    StateChange,
    Version,
)

router = APIRouter(prefix="/notices", tags=["Notice board"])
file_router = APIRouter(prefix="/files/notice-attachments", tags=["Private notice attachments"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]
PrivateStorage = Annotated[Storage, Depends(get_storage)]
Configuration = Annotated[Settings, Depends(get_settings)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.post("", response_model=Notice, status_code=201)
def create(data: NoticeCreate, actor: Authenticated, engine: Database):
    return service.create(engine, actor, data)


@router.get("", response_model=NoticePage)
def listing(
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
    domain_id: UUID | None = None,
    state: NoticeState | None = None,
    manage: bool = False,
):
    return service.listing(engine, actor, limit, offset, domain_id, state, manage)


@router.get("/{notice_id}", response_model=Notice)
def detail(notice_id: UUID, actor: Authenticated, engine: Database):
    return service.detail(engine, actor, notice_id)


@router.patch("/{notice_id}", response_model=Notice)
def update(notice_id: UUID, data: NoticeUpdate, actor: Authenticated, engine: Database):
    return service.update(engine, actor, notice_id, data)


@router.post("/{notice_id}/publish", response_model=Notice)
def publish(notice_id: UUID, data: Version, actor: Authenticated, engine: Database):
    return service.publish(engine, actor, notice_id, data)


@router.post("/{notice_id}/schedule", response_model=Notice)
def schedule(notice_id: UUID, data: Schedule, actor: Authenticated, engine: Database):
    return service.schedule(engine, actor, notice_id, data)


@router.post("/{notice_id}/cancel-schedule", response_model=Notice)
def cancel_schedule(notice_id: UUID, data: Version, actor: Authenticated, engine: Database):
    return service.cancel_schedule(engine, actor, notice_id, data)


@router.post("/{notice_id}/state", response_model=Notice)
def state(notice_id: UUID, data: StateChange, actor: Authenticated, engine: Database):
    return service.change_state(engine, actor, notice_id, data)


@router.post("/{notice_id}/pin", response_model=Notice)
def pin(notice_id: UUID, data: Pin, actor: Authenticated, engine: Database):
    return service.pin(engine, actor, notice_id, data)


@router.get("/{notice_id}/targeting", response_model=Audience)
def targeting(notice_id: UUID, actor: Authenticated, engine: Database):
    return service.targeting(engine, actor, notice_id)


@router.get("/{notice_id}/recipients", response_model=RecipientPage)
@router.get("/{notice_id}/acknowledgements", response_model=RecipientPage)
def recipients(
    notice_id: UUID,
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
    outstanding: bool = False,
):
    return service.recipients(engine, actor, notice_id, limit, offset, outstanding)


@router.post("/{notice_id}/acknowledge", response_model=Acknowledgement)
def acknowledge(notice_id: UUID, data: AckInput, actor: Authenticated, engine: Database):
    return service.acknowledge(engine, actor, notice_id)


@router.get(
    "/{notice_id}/acknowledgements/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def export(notice_id: UUID, actor: Authenticated, engine: Database):
    return Response(
        service.export_acknowledgements(engine, actor, notice_id),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="acknowledgements.csv"'},
    )


@router.get("/{notice_id}/history", response_model=HistoryPage)
def history(
    notice_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.history(engine, actor, notice_id, limit, offset)


@router.post(
    "/{notice_id}/attachment",
    response_model=Attachment,
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in ("application/pdf", "image/png", "image/jpeg")
            },
        }
    },
)
async def upload(
    notice_id: UUID,
    request: Request,
    actor: Annotated[Principal, Depends(require("notices.manage"))],
    engine: Database,
    storage: PrivateStorage,
    settings: Configuration,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
):
    # Same bounded raw-body upload convention as requisitions and donation photographs.
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > settings.upload_max_bytes:
            raise ServiceError(413, "Document exceeds upload limit")
    return files.attach(
        engine,
        storage,
        actor,
        notice_id,
        bytes(data),
        filename,
        request.headers.get("content-type", ""),
        settings.upload_max_bytes,
    )


@file_router.get(
    "/{asset_id}/content",
    response_class=Response,
    responses={
        200: {
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in ("application/pdf", "image/png", "image/jpeg")
            }
        }
    },
)
def download(asset_id: UUID, actor: Authenticated, engine: Database, storage: PrivateStorage):
    data, mime = files.download(engine, storage, actor, asset_id)
    return Response(
        data,
        media_type=mime,
        headers={"Content-Disposition": 'attachment; filename="notice-attachment"'},
    )
