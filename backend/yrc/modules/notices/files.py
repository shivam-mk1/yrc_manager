import hashlib
import secrets

from sqlalchemy import text

from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.files.service import read_verified
from yrc.modules.files.validation import verify_document
from yrc.modules.notices.contracts import Attachment
from yrc.modules.notices.service import log, row


def attach(engine, storage, actor, notice_id, data, filename, mime, maximum):
    with engine.connect() as conn:
        before = row(conn, actor, notice_id, manage=True)
        if before["state"] != "DRAFT":
            raise ServiceError(409, "Only drafts accept attachments")
    verified_mime = verify_document(data, filename, mime, maximum)
    key = secrets.token_hex(32)
    try:
        storage.put(key, data, verified_mime)
    except Exception as exc:
        try:
            storage.delete(key)
        except Exception:
            pass
        raise ServiceError(503, "Private attachment storage unavailable") from exc
    # No compensating delete after any database failure/uncertain commit. A private
    # orphan is safer than removing a possibly committed attachment;reconcile later.
    with engine.begin() as conn:
        current = row(conn, actor, notice_id, manage=True, lock=True)
        if current["state"] != "DRAFT" or current["version"] != before["version"]:
            raise ServiceError(409, "Notice changed during upload")
        asset = (
            conn.execute(
                text("""INSERT INTO file_assets(uploaded_by_user_id,asset_type,
          storage_key,original_filename,mime_type,size_bytes,sha256,storage_backend,verified_at)
          VALUES (:actor,'NOTICE_ATTACHMENT',:key,:name,:mime,:size,:sha,:backend,NOW())
          RETURNING *"""),
                {
                    "actor": actor.user_id,
                    "key": key,
                    "name": filename,
                    "mime": verified_mime,
                    "size": len(data),
                    "sha": hashlib.sha256(data).hexdigest(),
                    "backend": storage.backend,
                },
            )
            .mappings()
            .one()
        )
        saved = (
            conn.execute(
                text("""UPDATE notices SET attachment_file_id=:asset,
          attachment_uploaded_by_user_id=:actor WHERE id=:id RETURNING *"""),
                {"id": notice_id, "asset": asset["id"], "actor": actor.user_id},
            )
            .mappings()
            .one()
        )
        log(conn, actor, saved, "ATTACHMENT_CHANGED", current, ["attachment_file_id"])
        return Attachment(**asset)


def download(engine, storage, actor, asset_id):
    with engine.begin() as conn:
        notice_id = conn.execute(
            text("""SELECT n.id FROM notices n WHERE n.attachment_file_id=:id
          AND ((:manage AND (:global OR n.domain_id=ANY(CAST(:domains AS uuid[]))))
           OR (n.state='PUBLISHED' AND (n.expires_at IS NULL OR n.expires_at>NOW())
             AND EXISTS(SELECT 1 FROM notice_recipients r
               WHERE r.notice_id=n.id AND r.user_id=:user)))
          ORDER BY n.id LIMIT 1"""),
            {
                "id": asset_id,
                "manage": actor.can("notices.manage"),
                "global": actor.manages_domain(None),
                "domains": list(actor.domain_ids),
                "user": actor.user_id,
            },
        ).scalar_one_or_none()
        if notice_id is None:
            raise ServiceError(404, "Attachment not found")
        row(conn, actor, notice_id)
        asset = (
            conn.execute(
                text("SELECT * FROM file_assets WHERE id=:id AND asset_type='NOTICE_ATTACHMENT'"),
                {"id": asset_id},
            )
            .mappings()
            .first()
        )
        if asset is None:
            raise ServiceError(404, "Attachment not found")
        data = read_verified(storage, asset)
        append_audit(conn, actor.user_id, "notices.attachment.read", "notice", notice_id)
        return data, asset["mime_type"]
