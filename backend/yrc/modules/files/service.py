import hashlib
import secrets

from sqlalchemy import Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.files.storage import Storage
from yrc.modules.files.validation import verify_document


def upload(engine: Engine, storage: Storage, actor: Principal, data: bytes,
           filename: str, mime: str, max_bytes: int) -> dict:
    mime = verify_document(data, filename, mime, max_bytes)
    key, digest = secrets.token_hex(32), hashlib.sha256(data).hexdigest()
    try:
        storage.put(key, data, mime)
    except Exception as exc:
        # Adapters clean partial writes. Also handle failed finalization of generated keys.
        try:
            storage.delete(key)
        except Exception:
            pass
        raise ServiceError(503, "Private document storage unavailable") from exc
    try:
        with engine.begin() as conn:
            asset = conn.execute(text("""
                INSERT INTO file_assets(uploaded_by_user_id,asset_type,storage_key,
                    original_filename,mime_type,size_bytes,sha256,storage_backend,verified_at)
                VALUES (:user,'REQUISITION_SLIP',:key,:name,:mime,:size,:digest,:backend,NOW())
                RETURNING id, mime_type, size_bytes, sha256, verified_at
            """), {"user": actor.user_id, "key": key, "name": filename, "mime": mime,
                   "size": len(data), "digest": digest,
                   "backend": storage.backend}).mappings().one()
            job = conn.execute(text("""
                INSERT INTO ocr_extractions(file_asset_id) VALUES (:id) RETURNING id
            """), {"id": asset["id"]}).scalar_one()
            append_audit(conn, actor.user_id, "files.upload", "file", asset["id"])
            return {**asset, "asset_type": "REQUISITION_SLIP", "ocr_extraction_id": job,
                    "ocr_status": "QUEUED"}
    except Exception:
        # Recheck after rollback. An unavailable/ambiguous commit must not cause deletion
        # of an object that might be referenced by a committed row.
        try:
            with engine.connect() as conn:
                exists = conn.execute(text("SELECT 1 FROM file_assets WHERE storage_key=:key"),
                                      {"key": key}).scalar_one_or_none()
            if not exists:
                storage.delete(key)
        except Exception:
            pass  # Private orphans are reconciled by operators after database recovery.
        raise


def read_verified(storage: Storage, asset) -> bytes:
    if asset["verified_at"] is None or asset["storage_backend"] != storage.backend:
        raise ServiceError(503, "Verified private document unavailable")
    try:
        data = storage.get(asset["storage_key"])
    except Exception as exc:
        raise ServiceError(503, "Private document unavailable") from exc
    if len(data) != asset["size_bytes"] or hashlib.sha256(data).hexdigest() != asset["sha256"]:
        raise ServiceError(503, "Private document integrity check failed")
    return data
