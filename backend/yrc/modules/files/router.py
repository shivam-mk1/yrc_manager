from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import Engine, text
from starlette.concurrency import run_in_threadpool

from yrc.core.config import Settings, get_settings
from yrc.core.db import get_engine
from yrc.core.errors import ServiceError
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.files import service
from yrc.modules.files.storage import Storage, get_storage
from yrc.modules.files.validation import verify_document
from yrc.modules.public_media import documents
from yrc.modules.public_media.contracts import DocumentUpload, LegacyUpload
from yrc.modules.public_media.provider import PublicMedia, get_public_media
from yrc.modules.requests.policy import sensitive_access

router = APIRouter(prefix="/files", tags=["Private requisitions"])


@router.post(
    "/requisitions",
    status_code=201,
    response_model=DocumentUpload | LegacyUpload,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in ("application/pdf", "image/png", "image/jpeg")
            },
        },
    },
)
async def upload_requisition(
    request: Request,
    actor: Annotated[Principal, Depends(current_principal)],
    engine: Annotated[Engine, Depends(get_engine)],
    storage: Annotated[Storage, Depends(get_storage)],
    settings: Annotated[Settings, Depends(get_settings)],
    public_media: Annotated[PublicMedia | None, Depends(get_public_media)],
    filename: Annotated[str, Query(min_length=1, max_length=255)],
):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > settings.upload_max_bytes:
            raise ServiceError(413, "Document exceeds upload limit")
        data.extend(chunk)
    if public_media is not None:
        return await run_in_threadpool(
            documents.upload,
            engine,
            public_media,
            actor,
            bytes(data),
            filename,
            request.headers.get("content-type", ""),
            settings,
        )
    if (
        filename.lower().endswith(".pdf")
        or request.headers.get("content-type", "").split(";")[0] == "application/pdf"
    ):
        # Validate unsafe PDFs consistently,then fail closed instead of storing a new original.
        await run_in_threadpool(
            verify_document,
            bytes(data),
            filename,
            request.headers.get("content-type", ""),
            settings.upload_max_bytes,
        )
        raise ServiceError(503, "PDF requisitions require configured public image storage")
    return await run_in_threadpool(
        service.upload,
        engine,
        storage,
        actor,
        bytes(data),
        filename,
        request.headers.get("content-type", ""),
        settings.upload_max_bytes,
    )


@router.get("/{asset_id}/content")
def download(
    asset_id: UUID,
    actor: Annotated[Principal, Depends(current_principal)],
    engine: Annotated[Engine, Depends(get_engine)],
    storage: Annotated[Storage, Depends(get_storage)],
    public_media: Annotated[PublicMedia | None, Depends(get_public_media)],
):
    with engine.begin() as conn:
        asset = (
            conn.execute(text("SELECT * FROM file_assets WHERE id=:id"), {"id": asset_id})
            .mappings()
            .first()
        )
        if asset is None or asset["asset_type"] != "REQUISITION_SLIP":
            raise ServiceError(404, "Document not found")
        allowed = asset["uploaded_by_user_id"] == actor.user_id
        if not allowed:
            request = (
                conn.execute(
                    text("""
                SELECT * FROM blood_requests WHERE requisition_file_id=:id
            """),
                    {"id": asset_id},
                )
                .mappings()
                .first()
            )
            allowed = request is not None and sensitive_access(conn, actor, request)
        if not allowed:
            raise ServiceError(404, "Document not found")
        if asset["mime_type"] == "application/pdf":
            raise ServiceError(409, "Legacy PDF requires page-image conversion")
        data = (
            documents.read_verified(public_media, asset)
            if asset["storage_backend"] == "cloudinary"
            else service.read_verified(storage, asset)
        )
        append_audit(conn, actor.user_id, "files.read", "file", asset_id)
    suffix = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}[asset["mime_type"]]
    return Response(
        data,
        media_type=asset["mime_type"],
        headers={
            "Content-Disposition": f'attachment; filename="requisition.{suffix}"',
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )
