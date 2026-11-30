import hashlib
import secrets
from uuid import UUID

from sqlalchemy import Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.donations.service import get_row
from yrc.modules.donors.policy import manages, require
from yrc.modules.files.service import read_verified
from yrc.modules.files.storage import Storage
from yrc.modules.files.validation import verify_document


def attach(engine: Engine, storage: Storage, actor: Principal, donation_id: UUID,
           data: bytes, filename: str, mime: str, maximum: int) -> UUID:
    require(actor, "donation.record")
    with engine.connect() as conn:
        before = get_row(conn, donation_id)
        if before["recorded_by_user_id"] != actor.user_id:
            raise ServiceError(404, "Donation not found")
        if before["photo_file_id"] is not None:
            raise ServiceError(409, "Donation photograph already attached")
    if not filename.lower().endswith((".png", ".jpg", ".jpeg")):
        raise ServiceError(415, "Donation photographs must be JPEG or PNG")
    mime = verify_document(data, filename, mime, maximum)
    key = secrets.token_hex(32)
    try:
        storage.put(key, data, mime)
    except Exception as exc:
        try:
            storage.delete(key)
        except Exception:
            pass
        raise ServiceError(503, "Private photograph storage unavailable") from exc
    # A rollback acknowledgement before any commit attempt is the only database
    # failure path that permits synchronous deletion. A fresh reader's absence
    # cannot establish this: the original transaction might still commit.
    with engine.connect() as conn:
        transaction = conn.begin()
        commit_attempted = False
        try:
            if before["request_id"]:
                conn.execute(text("SELECT id FROM blood_requests WHERE id=:id FOR UPDATE"),
                             {"id": before["request_id"]})
            current = get_row(conn, donation_id, lock=True)
            if current["recorded_by_user_id"] != actor.user_id:
                raise ServiceError(404, "Donation not found")
            if current["photo_file_id"] is not None:
                raise ServiceError(409, "Donation photograph already attached")
            asset = conn.execute(text("""
                INSERT INTO file_assets(uploaded_by_user_id,asset_type,storage_key,
                    original_filename,
                    mime_type,size_bytes,sha256,storage_backend,verified_at)
                VALUES (:actor,'DONATION_PHOTO',:key,:name,:mime,:size,:digest,:backend,NOW())
                RETURNING id
            """), {"actor": actor.user_id, "key": key, "name": filename, "mime": mime,
                   "size": len(data), "digest": hashlib.sha256(data).hexdigest(),
                   "backend": storage.backend}).scalar_one()
            conn.execute(text("UPDATE donations SET photo_file_id=:file WHERE id=:id"),
                         {"id": donation_id, "file": asset})
            append_audit(conn, actor.user_id, "donation.photo.attach", "donation", donation_id)
            commit_attempted = True
            transaction.commit()
        except Exception:
            if not commit_attempted and transaction.is_active and not conn.invalidated:
                try:
                    transaction.rollback()
                except Exception:
                    pass  # No positive rollback acknowledgement: retain private bytes.
                else:
                    if not conn.invalidated and not conn.in_transaction():
                        try:
                            storage.delete(key)
                        except Exception:
                            pass  # Confirmed orphan; later reconciliation may remove it.
            # Never compensate a failed/uncertain commit, even if rollback or a
            # verification query afterward appears successful. Connection close
            # is best effort; private orphan reconciliation remains operational.
            raise
    return asset


def download(engine: Engine, storage: Storage, actor: Principal, asset_id: UUID):
    with engine.begin() as conn:
        donation = conn.execute(text("SELECT * FROM donations WHERE photo_file_id=:id"),
                                {"id": asset_id}).mappings().first()
        if donation is None:
            raise ServiceError(404, "Photograph not found")
        allowed = donation["recorded_by_user_id"] == actor.user_id or (
            manages(actor, donation["domain_id"]) and (actor.can("donor.manage") or (
                actor.can("request.manage") and actor.can("request.view"))))
        if not allowed:
            raise ServiceError(404, "Photograph not found")
        asset = conn.execute(text("SELECT * FROM file_assets WHERE id=:id"),
                             {"id": asset_id}).mappings().one()
        if asset["asset_type"] != "DONATION_PHOTO":
            raise ServiceError(404, "Photograph not found")
        data = read_verified(storage, asset)
        append_audit(conn, actor.user_id, "donation.photo.read", "file", asset_id)
        return data, asset["mime_type"]
