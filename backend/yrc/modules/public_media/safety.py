"""Positive rollback permits compensation;uncertain commits NEVER permit deletion."""

import hashlib
import io
import logging
import secrets
from uuid import uuid4

from PIL import Image

from yrc.core.errors import ServiceError
from yrc.modules.files.validation import verify_document

logger = logging.getLogger(__name__)


def note(code, operation, public_id):
    logger.warning("public_media event=%s operation=%s object=%s", code, operation, public_id)


def cleanup(provider, receipts, operation):
    for item in receipts:
        try:
            provider.delete(item.public_id)
        except Exception:
            note("CLEANUP_FAILED_RETAINED", operation, item.public_id)
        else:
            note("CLEANUP_CONFIRMED", operation, item.public_id)


def verified_upload(provider, data, folder, maximum, receipts, operation, mime="image/png"):
    if len(data) > maximum:
        raise ServiceError(413, "Rendered image exceeds upload limit")
    public_id = folder + "/" + secrets.token_hex(32)
    try:
        item = provider.upload(data, public_id, mime)
    except Exception as exc:
        # External upload acknowledgement may be lost;never claim absence or cleanup.
        note("UPLOAD_UNCONFIRMED_RETAINED", operation, public_id)
        raise ServiceError(503, "Public image upload unavailable") from exc
    if item.public_id != public_id:
        note("UPLOAD_UNCONFIRMED_RETAINED", operation, public_id)
        raise ServiceError(503, "Unexpected public image response")
    receipts.append(item)
    try:
        delivered = provider.read(item.public_id, item.secure_url, maximum)
        verify_document(
            delivered, "image.jpg" if mime == "image/jpeg" else "image.png", mime, maximum
        )
        with Image.open(io.BytesIO(data)) as original, Image.open(io.BytesIO(delivered)) as image:
            if delivered != data or original.size != image.size:
                raise ValueError("Provider changed original image bytes")
            width, height = image.size
        return {
            "mime": mime,
            "key": public_id.rsplit("/", 1)[1],
            "public_id": public_id,
            "url": item.secure_url,
            "sha": hashlib.sha256(delivered).hexdigest(),
            "size": len(delivered),
            "width": width,
            "height": height,
        }
    except Exception as exc:
        raise ServiceError(503, "Public image verification failed") from exc


def commit_uploaded(engine, provider, receipts, operation, write):
    conn, tx, attempted = None, None, False
    try:
        conn = engine.connect()
        tx = conn.begin()
        result = write(conn)
        attempted = True
        tx.commit()
        return result
    except Exception:
        certain = tx is None and not attempted
        if not attempted and tx is not None and tx.is_active and not conn.invalidated:
            try:
                tx.rollback()
            except Exception:
                pass
            else:
                certain = not conn.invalidated and not conn.in_transaction()
        if certain:
            cleanup(provider, receipts, operation)
        else:
            for item in receipts:
                note("COMMIT_UNCERTAIN_RETAINED", operation, item.public_id)
        raise
    finally:
        if conn is not None:
            conn.close()


def operation_id():
    return uuid4()
