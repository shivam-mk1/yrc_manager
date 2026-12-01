from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from yrc.core.config import Settings, get_settings
from yrc.core.db import get_engine
from yrc.core.errors import ServiceError
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.public_media import documents, donor_images
from yrc.modules.public_media.contracts import Document, DocumentUpload, DonorImage
from yrc.modules.public_media.provider import PublicMedia, get_public_media
from yrc.modules.public_media.rendering import configured_limits

router = APIRouter(tags=["Public requisition and donor images"])
Actor = Annotated[Principal, Depends(current_principal)]
Database = Annotated[Engine, Depends(get_engine)]
Provider = Annotated[PublicMedia | None, Depends(get_public_media)]
Config = Annotated[Settings, Depends(get_settings)]
BINARY = {
    "requestBody": {
        "required": True,
        "content": {
            m: {"schema": {"type": "string", "format": "binary"}}
            for m in ("application/pdf", "image/png", "image/jpeg")
        },
    }
}

IMAGE_BINARY = {
    "requestBody": {
        "required": True,
        "content": {
            mime: {"schema": {"type": "string", "format": "binary"}}
            for mime in ("image/png", "image/jpeg")
        },
    }
}


async def read_upload(request, maximum):
    output = bytearray()
    async for chunk in request.stream():
        if len(output) + len(chunk) > maximum:
            raise ServiceError(413, "Upload exceeds limit")
        output.extend(chunk)
    return bytes(output)


@router.post(
    "/files/requisition-documents",
    response_model=DocumentUpload,
    status_code=201,
    openapi_extra=BINARY,
)
async def upload_document(
    request: Request,
    actor: Actor,
    engine: Database,
    provider: Provider,
    settings: Config,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
):
    data = await read_upload(request, settings.upload_max_bytes)
    return await run_in_threadpool(
        documents.upload,
        engine,
        provider,
        actor,
        data,
        filename,
        request.headers.get("content-type", ""),
        settings,
    )


@router.get("/files/requisition-documents/{document_id}", response_model=Document)
def document_detail(document_id: UUID, actor: Actor, engine: Database):
    return documents.detail(engine, actor, document_id)


@router.post(
    "/donors/{donor_id}/image",
    response_model=DonorImage,
    status_code=201,
    openapi_extra=IMAGE_BINARY,
)
async def upload_donor_image(
    donor_id: UUID,
    request: Request,
    actor: Actor,
    engine: Database,
    provider: Provider,
    settings: Config,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
    version: Annotated[int, Query(ge=1)],
):
    if not actor.can("donor.manage"):
        raise ServiceError(403, "Permission denied")
    data = await read_upload(request, settings.public_image_max_bytes)
    return await run_in_threadpool(
        donor_images.upload,
        engine,
        provider,
        actor,
        donor_id,
        version,
        data,
        filename,
        request.headers.get("content-type", ""),
        settings.public_image_max_bytes,
        configured_limits(settings),
    )
