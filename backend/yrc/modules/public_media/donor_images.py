from sqlalchemy import text

from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.donors.policy import manages, require
from yrc.modules.donors.repository import get_donor
from yrc.modules.public_media import repository as repo
from yrc.modules.public_media import safety
from yrc.modules.public_media.contracts import DonorImage
from yrc.modules.public_media.rendering import validated_image


def eligible(conn, actor, donor_id, version, lock=False):
    row = get_donor(conn, donor_id, lock=lock)
    if not manages(actor, row["domain_id"]):
        raise ServiceError(404, "Donor not found")
    if row["version"] != version:
        raise ServiceError(409, "Donor version conflict")
    if not row["is_active"]:
        raise ServiceError(409, "Inactive donor")
    return row


def upload(engine, provider, actor, donor_id, version, data, filename, mime, maximum, limits=None):
    require(actor, "donor.manage")
    if provider is None:
        raise ServiceError(503, "Public media is disabled")
    with engine.connect() as conn:
        eligible(conn, actor, donor_id, version)
    image = validated_image(data, filename, mime, maximum, limits)
    receipts, operation = [], safety.operation_id()
    try:
        value = safety.verified_upload(
            provider,
            image,
            "yrc/donor-images",
            maximum,
            receipts,
            operation,
            "image/jpeg" if image.startswith(b"\xff\xd8\xff") else "image/png",
        )
    except Exception:
        safety.cleanup(provider, receipts, operation)
        raise

    def write(conn):
        before = eligible(conn, actor, donor_id, version, True)
        asset = repo.insert_asset(
            conn,
            actor.user_id,
            value,
            "DONOR_IMAGE",
            "donor-image." + ("jpg" if value["mime"] == "image/jpeg" else "png"),
        )
        updated = conn.execute(
            text("""UPDATE donor_profiles SET image_file_id=:asset WHERE id=:id
            RETURNING version"""),
            {"asset": asset["id"], "id": donor_id},
        ).scalar_one()
        conn.execute(
            text("""INSERT INTO donor_image_history(donor_profile_id,actor_user_id,
            old_file_id,new_file_id,profile_version) VALUES (:donor,:actor,:old,:new,:version)"""),
            {
                "donor": donor_id,
                "actor": actor.user_id,
                "old": before["image_file_id"],
                "new": asset["id"],
                "version": updated,
            },
        )
        if before["image_file_id"]:
            conn.execute(
                text("""INSERT INTO public_media_deletions(file_asset_id,donor_profile_id)
                VALUES (:old,:donor)"""),
                {"old": before["image_file_id"], "donor": donor_id},
            )
        append_audit(
            conn, actor.user_id, "donor.image_update", "donor", donor_id, {"version": updated}
        )
        return DonorImage(
            donor_id=donor_id,
            asset_id=asset["id"],
            image_url=asset["secure_url"],
            version=updated,
            verified_at=asset["verified_at"],
        )

    result = safety.commit_uploaded(engine, provider, receipts, operation, write)
    # Only reached after acknowledged replacement commit. Failed/uncertain commits
    # NEVER attempt to delete either the old or new image.
    try:
        process_deletion(engine, provider, donor_id)
    except Exception:
        safety.note("RETIREMENT_RETRY_REQUIRED", operation, "committed-deletion-queue")
    return result


def process_deletion(engine, provider, donor_id=None):
    if provider is None:
        return False
    with engine.begin() as conn:
        row = (
            conn.execute(
                text("""SELECT d.*,f.cloudinary_public_id FROM public_media_deletions d
            JOIN file_assets f ON f.id=d.file_asset_id WHERE d.status='PENDING'
            AND (CAST(:donor AS uuid) IS NULL OR d.donor_profile_id=:donor)
            ORDER BY d.created_at,d.id FOR UPDATE OF d SKIP LOCKED LIMIT 1"""),
                {"donor": donor_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return False
        try:
            provider.delete(row["cloudinary_public_id"])
        except Exception:
            conn.execute(
                text(
                    "UPDATE public_media_deletions SET attempt_count=attempt_count+1,"
                    "last_safe_error='DELETE_UNCONFIRMED' WHERE id=:id"
                ),
                {"id": row["id"]},
            )
            safety.note("RETIREMENT_DELETE_UNCONFIRMED", row["id"], row["cloudinary_public_id"])
        else:
            conn.execute(
                text(
                    "UPDATE public_media_deletions SET status='DELETED',deleted_at=NOW(),"
                    "attempt_count=attempt_count+1,last_safe_error=NULL WHERE id=:id"
                ),
                {"id": row["id"]},
            )
    return True
