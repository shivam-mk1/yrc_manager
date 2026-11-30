from uuid import UUID

from sqlalchemy import Engine, text

from yrc.core.config import Settings
from yrc.core.errors import ServiceError
from yrc.core.security import token_digest
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.notifications.contracts import Device, DevicePage, DeviceRegister


def register(engine: Engine, actor: Principal, data: DeviceRegister, settings: Settings) -> Device:
    # Reservation commits independently, so failed/conflicting attempts also count.
    with engine.begin() as conn:
        attempts = conn.execute(
            text("""
            INSERT INTO device_registration_limits(user_id,attempts,window_started_at)
            VALUES (:user,1,NOW()) ON CONFLICT(user_id) DO UPDATE SET
              attempts=CASE WHEN device_registration_limits.window_started_at <
                NOW()-INTERVAL '10 minutes' THEN 1 ELSE device_registration_limits.attempts+1 END,
              window_started_at=CASE WHEN device_registration_limits.window_started_at <
                NOW()-INTERVAL '10 minutes' THEN NOW()
                ELSE device_registration_limits.window_started_at END RETURNING attempts
        """),
            {"user": actor.user_id},
        ).scalar_one()
    if attempts > settings.device_registration_limit:
        raise ServiceError(429, "Device registration rate limit exceeded")
    raw = data.token.get_secret_value()
    digest = token_digest(raw)
    with engine.begin() as conn:
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
            {"key": "device:" + digest},
        )
        conn.execute(
            text("SELECT id FROM users WHERE id=:user FOR UPDATE"), {"user": actor.user_id}
        ).scalar_one()
        previous = (
            conn.execute(
                text("""
            SELECT * FROM device_tokens WHERE token_hash=:hash FOR UPDATE
        """),
                {"hash": digest},
            )
            .mappings()
            .first()
        )
        if previous and previous["user_id"] != actor.user_id:
            raise ServiceError(409, "Device registration conflicts with an existing record")
        count = conn.execute(
            text("""
            SELECT COUNT(*) FROM device_tokens WHERE user_id=:user AND is_active
        """),
            {"user": actor.user_id},
        ).scalar_one()
        if (not previous or not previous["is_active"]) and count >= settings.push_max_devices:
            raise ServiceError(409, "Active device limit reached")
        if previous:
            row = (
                conn.execute(
                    text("""
                UPDATE device_tokens SET is_active=TRUE,platform=:platform,last_seen_at=NOW()
                WHERE id=:id RETURNING *
            """),
                    {"id": previous["id"], "platform": data.platform},
                )
                .mappings()
                .one()
            )
        else:
            row = (
                conn.execute(
                    text("""
                INSERT INTO device_tokens(user_id,device_token,token_hash,platform)
                VALUES (:user,:token,:hash,:platform) RETURNING *
            """),
                    {
                        "user": actor.user_id,
                        "token": raw,
                        "hash": digest,
                        "platform": data.platform,
                    },
                )
                .mappings()
                .one()
            )
        append_audit(
            conn, actor.user_id, "device.register", "device", row["id"], {"platform": data.platform}
        )
        return Device(**row)


def listing(engine: Engine, actor: Principal, limit: int, offset: int) -> DevicePage:
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
            SELECT id,platform,is_active,last_seen_at FROM device_tokens WHERE user_id=:user
            ORDER BY last_seen_at DESC,id DESC LIMIT :limit OFFSET :offset
        """),
            {"user": actor.user_id, "limit": limit, "offset": offset},
        ).mappings()
        return DevicePage(items=[Device(**r) for r in rows], limit=limit, offset=offset)


def remove(engine: Engine, actor: Principal, device_id: UUID) -> None:
    with engine.begin() as conn:
        row = (
            conn.execute(
                text("""
            SELECT * FROM device_tokens WHERE id=:id AND user_id=:user FOR UPDATE
        """),
                {"id": device_id, "user": actor.user_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ServiceError(404, "Device not found")
        if row["is_active"]:
            conn.execute(
                text("UPDATE device_tokens SET is_active=FALSE WHERE id=:id"), {"id": device_id}
            )
            append_audit(conn, actor.user_id, "device.deactivate", "device", device_id)
