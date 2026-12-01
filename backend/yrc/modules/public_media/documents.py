import hashlib
from contextlib import closing

from sqlalchemy import text

from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.files.validation import verify_document
from yrc.modules.public_media import repository as repo
from yrc.modules.public_media import safety
from yrc.modules.public_media.contracts import DocumentUpload
from yrc.modules.public_media.rendering import configured_limits, page_count, pages
from yrc.modules.requests.policy import sensitive_access


def upload(engine, provider, actor, data, filename, mime, settings):
    if provider is None:
        raise ServiceError(503, "Public media is disabled")
    actual = verify_document(data, filename, mime, settings.upload_max_bytes)
    limits = configured_limits(settings)
    count = page_count(data, actual, limits)
    digest = hashlib.sha256(data).hexdigest()
    with engine.connect() as conn:
        if conn.execute(
            text("""SELECT 1 FROM requisition_documents WHERE uploaded_by_user_id=:user
            AND source_sha256=:sha AND storage_mode='PUBLIC_IMAGES' """),
            {"user": actor.user_id, "sha": digest},
        ).scalar_one_or_none():
            raise ServiceError(409, "Requisition document already uploaded")
    receipts, metadata, operation = [], [], safety.operation_id()
    try:
        with closing(
            pages(
                data,
                filename,
                actual,
                settings.upload_max_bytes,
                settings.requisition_render_max_bytes,
                limits,
            )
        ) as rendered:
            for number, image in enumerate(rendered, 1):
                value = safety.verified_upload(
                    provider,
                    image,
                    "yrc/requisition-pages",
                    settings.public_image_max_bytes,
                    receipts,
                    operation,
                    "image/png" if actual == "application/pdf" else actual,
                )
                metadata.append((number, value))
        if len(metadata) != count:
            raise ServiceError(422, "Incomplete rendered requisition")
    except Exception:
        safety.cleanup(provider, receipts, operation)
        raise

    def write(conn):
        document_id = conn.execute(
            text("""INSERT INTO requisition_documents(uploaded_by_user_id,
            original_filename,original_mime_type,original_size,source_sha256,page_count,storage_mode)
            VALUES (:actor,:name,:mime,:size,:sha,:count,'PUBLIC_IMAGES') RETURNING id"""),
            {
                "actor": actor.user_id,
                "name": filename,
                "mime": actual,
                "size": len(data),
                "sha": digest,
                "count": count,
            },
        ).scalar_one()
        anchor = None
        for number, value in metadata:
            asset = repo.insert_asset(
                conn,
                actor.user_id,
                value,
                "REQUISITION_SLIP",
                f"page-{number}." + ("jpg" if value["mime"] == "image/jpeg" else "png"),
            )
            anchor = anchor or asset["id"]
            conn.execute(
                text("""INSERT INTO requisition_document_pages(document_id,file_asset_id,
                page_number) VALUES (:doc,:asset,:number)"""),
                {"doc": document_id, "asset": asset["id"], "number": number},
            )
        job = conn.execute(
            text("""INSERT INTO ocr_extractions(file_asset_id,requisition_document_id)
            VALUES (:asset,:doc) RETURNING id"""),
            {"asset": anchor, "doc": document_id},
        ).scalar_one()
        append_audit(
            conn,
            actor.user_id,
            "files.public_upload",
            "requisition_document",
            document_id,
            {"count": count},
        )
        return DocumentUpload(
            **repo.response(conn, document_id).model_dump(), id=anchor, ocr_extraction_id=job
        )

    return safety.commit_uploaded(engine, provider, receipts, operation, write)


def detail(engine, actor, document_id):
    with engine.connect() as conn:
        row = repo.document(conn, document_id)
        allowed = row["uploaded_by_user_id"] == actor.user_id
        if not allowed and row["blood_request_id"]:
            request = (
                conn.execute(
                    text("SELECT * FROM blood_requests WHERE id=:id"),
                    {"id": row["blood_request_id"]},
                )
                .mappings()
                .one()
            )
            allowed = sensitive_access(conn, actor, request)
        if not allowed:
            raise ServiceError(404, "Document not found")
        return repo.response(conn, document_id)


def read_verified(provider, asset, maximum=25 * 1024 * 1024):
    if provider is None or asset["storage_backend"] != "cloudinary" or not asset["verified_at"]:
        raise ServiceError(503, "Public media provider unavailable")
    try:
        data = provider.read(asset["cloudinary_public_id"], asset["secure_url"], maximum)
        if len(data) != asset["size_bytes"] or hashlib.sha256(data).hexdigest() != asset["sha256"]:
            raise ValueError("Stored image checksum mismatch")
        return data
    except Exception as exc:
        raise ServiceError(503, "Public image unavailable or integrity check failed") from exc
