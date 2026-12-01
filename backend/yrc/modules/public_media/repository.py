from sqlalchemy import text

from yrc.core.errors import ServiceError
from yrc.modules.public_media.contracts import Document, Page


def document(conn, document_id):
    row = (
        conn.execute(text("SELECT * FROM requisition_documents WHERE id=:id"), {"id": document_id})
        .mappings()
        .first()
    )
    if row is None:
        raise ServiceError(404, "Document not found")
    return row


def ordered_assets(conn, document_id):
    return (
        conn.execute(
            text("""SELECT f.*,p.page_number FROM requisition_document_pages p
        JOIN file_assets f ON f.id=p.file_asset_id WHERE p.document_id=:id
        ORDER BY p.page_number"""),
            {"id": document_id},
        )
        .mappings()
        .all()
    )


def response(conn, document_id):
    row = document(conn, document_id)
    return Document(
        document_id=row["id"],
        **{
            k: row[k]
            for k in (
                "original_filename",
                "original_mime_type",
                "original_size",
                "source_sha256",
                "page_count",
                "storage_mode",
            )
        },
        pages=[
            Page(page_number=p["page_number"], asset_id=p["id"], url=p["secure_url"])
            for p in ordered_assets(conn, document_id)
        ],
    )


def insert_asset(conn, actor_id, value, asset_type, filename):
    return (
        conn.execute(
            text("""INSERT INTO file_assets(uploaded_by_user_id,asset_type,
        storage_key,original_filename,mime_type,size_bytes,sha256,storage_backend,verified_at,
        cloudinary_public_id,secure_url,image_width,image_height)
        VALUES (:actor,:type,:key,:name,:mime,:size,:sha,'cloudinary',NOW(),
        :public_id,:url,:width,:height) RETURNING *"""),
            {**value, "actor": actor_id, "type": asset_type, "name": filename},
        )
        .mappings()
        .one()
    )
