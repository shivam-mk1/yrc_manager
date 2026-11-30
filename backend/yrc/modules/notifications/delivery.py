"""Durable outbox leases. All post-provider writes are fenced by token and expiry."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import Engine, text

from yrc.core.config import Settings
from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.notifications.contracts import DeliveryHealth


@dataclass(frozen=True)
class Lease:
    id: UUID
    token: UUID
    notification_id: UUID
    recipient_id: UUID
    attempt: int
    maximum: int


def retry_delay(attempt: int) -> int:
    if attempt < 1:
        raise ValueError("Attempt must be positive")
    return min(3600, 5 * 2 ** min(attempt - 1, 10))


def _push(conn, notification, state):
    conn.execute(
        text("UPDATE notifications SET push_status=:state WHERE id=:id"),
        {"state": state, "id": notification},
    )


def park_disabled(engine: Engine, code: str, limit: int) -> int:
    assert code in {"PROVIDER_DISABLED", "NOT_CONFIGURED"}
    with engine.begin() as conn:
        exhausted = _reap_exhausted(conn, limit)
        rows = (
            conn.execute(
                text("""
            SELECT id,notification_id FROM notification_outbox
            WHERE next_attempt_at<=NOW() AND (status IN ('PENDING','RETRY','DISABLED')
              OR (status='LEASED' AND lease_expires_at<NOW()))
            ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT :limit
        """),
                {"limit": limit},
            )
            .mappings()
            .all()
        )
        for row in rows:
            conn.execute(
                text("""
                UPDATE notification_outbox SET status='DISABLED',last_error_code=:code,
                  next_attempt_at=NOW()+INTERVAL '1 minute',lease_owner=NULL,
                  lease_token=NULL,lease_expires_at=NULL WHERE id=:id
            """),
                {"id": row["id"], "code": code},
            )
            _push(conn, row["notification_id"], "NOT_REQUIRED")
        return len(rows) + exhausted


def claim(engine: Engine, owner: UUID, settings: Settings, limit: int = 1) -> list[Lease]:
    if not 1 <= limit <= 100:
        raise ValueError("Batch must be between 1 and 100")
    with engine.begin() as conn:
        _reap_exhausted(conn, limit)
        rows = (
            conn.execute(
                text("""
            SELECT * FROM notification_outbox WHERE next_attempt_at<=NOW()
              AND attempt_count<max_attempts AND (status IN ('PENDING','RETRY','DISABLED')
                OR (status='LEASED' AND lease_expires_at<NOW()))
            ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT :limit
        """),
                {"limit": limit},
            )
            .mappings()
            .all()
        )
        result = []
        for row in rows:
            token = uuid4()
            maximum = (
                settings.push_max_attempts if row["attempt_count"] == 0 else row["max_attempts"]
            )
            conn.execute(
                text("""
                UPDATE notification_outbox SET status='LEASED',attempt_count=attempt_count+1,
                  max_attempts=:max,lease_owner=:owner,lease_token=:token,
                  lease_expires_at=NOW()+make_interval(secs=>:seconds) WHERE id=:id
            """),
                {
                    "id": row["id"],
                    "max": maximum,
                    "owner": owner,
                    "token": token,
                    "seconds": settings.push_lease_seconds,
                },
            )
            _push(conn, row["notification_id"], "PENDING")
            result.append(
                Lease(
                    row["id"],
                    token,
                    row["notification_id"],
                    row["recipient_user_id"],
                    row["attempt_count"] + 1,
                    maximum,
                )
            )
        return result


def _current(conn, lease):
    return (
        conn.execute(
            text("""
        SELECT * FROM notification_outbox WHERE id=:id AND status='LEASED'
          AND lease_token=:token AND lease_expires_at>NOW() FOR UPDATE
    """),
            {"id": lease.id, "token": lease.token},
        )
        .mappings()
        .first()
    )


def targets(engine: Engine, lease: Lease, maximum: int):
    with engine.connect() as conn:
        active = conn.execute(
            text("SELECT is_active FROM users WHERE id=:id"), {"id": lease.recipient_id}
        ).scalar_one()
        if not active:
            return None
        return (
            conn.execute(
                text("""
            SELECT d.* FROM device_tokens d WHERE d.user_id=:user AND d.is_active
              AND NOT EXISTS(SELECT 1 FROM notification_deliveries sent
                WHERE sent.outbox_id=:outbox AND sent.device_id=d.id
                  AND sent.device_version=d.version)
            ORDER BY d.id LIMIT :limit
        """),
                {"user": lease.recipient_id, "outbox": lease.id, "limit": maximum},
            )
            .mappings()
            .all()
        )


def renew(engine: Engine, lease: Lease, seconds: int) -> bool:
    with engine.begin() as conn:
        if _current(conn, lease) is None:
            return False
        conn.execute(
            text("""
            UPDATE notification_outbox SET lease_expires_at=NOW()+make_interval(secs=>:seconds)
            WHERE id=:id
        """),
            {"id": lease.id, "seconds": seconds},
        )
        return True


def acknowledge(engine: Engine, lease: Lease, device, invalid: bool) -> bool:
    with engine.begin() as conn:
        if _current(conn, lease) is None:
            return False
        conn.execute(
            text("""
            INSERT INTO notification_deliveries(outbox_id,device_id,device_version,status)
            VALUES (:outbox,:device,:version,:state) ON CONFLICT DO NOTHING
        """),
            {
                "outbox": lease.id,
                "device": device["id"],
                "version": device["version"],
                "state": "INVALID" if invalid else "SENT",
            },
        )
        if invalid:
            conn.execute(
                text("""
                UPDATE device_tokens SET is_active=FALSE WHERE id=:id AND version=:version
            """),
                {"id": device["id"], "version": device["version"]},
            )
        return True


def finish(engine: Engine, lease: Lease, error: str | None = None) -> bool:
    if error not in {None, "DELIVERY_FAILED", "PROVIDER_AUTH", "NO_DEVICES", "RECIPIENT_INACTIVE"}:
        raise ValueError("Unsupported safe error code")
    with engine.begin() as conn:
        if _current(conn, lease) is None:
            return False
        parked = error in {"NO_DEVICES", "RECIPIENT_INACTIVE"}
        if parked:
            status, seconds = "DISABLED", 60
        elif error:
            status = "DEAD" if lease.attempt >= lease.maximum else "RETRY"
            seconds = retry_delay(lease.attempt)
        else:
            status, seconds = "DELIVERED", 0
        conn.execute(
            text("""
            UPDATE notification_outbox SET status=:status,last_error_code=:error,
              delivered_at=CASE WHEN :delivered THEN NOW() ELSE NULL END,
              next_attempt_at=NOW()+make_interval(secs=>:seconds),
              attempt_count=CASE WHEN :parked THEN GREATEST(attempt_count-1,0)
                ELSE attempt_count END,
              lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL WHERE id=:id
        """),
            {
                "id": lease.id,
                "status": status,
                "error": error,
                "parked": parked,
                "delivered": status == "DELIVERED",
                "seconds": seconds,
            },
        )
        _push(
            conn,
            lease.notification_id,
            "NOT_REQUIRED"
            if parked
            else ("SENT" if status == "DELIVERED" else "FAILED" if status == "DEAD" else "PENDING"),
        )
        return True


def has_success(engine: Engine, lease: Lease) -> bool:
    with engine.connect() as conn:
        return bool(
            conn.execute(
                text("""
            SELECT 1 FROM notification_deliveries WHERE outbox_id=:id AND status='SENT' LIMIT 1
        """),
                {"id": lease.id},
            ).scalar_one_or_none()
        )


def health(engine: Engine, actor: Principal) -> DeliveryHealth:
    if not actor.can("notifications.ops"):
        raise ServiceError(403, "Permission denied")
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
            SELECT status,COUNT(*) AS n FROM notification_outbox GROUP BY status
        """)
        )
        states = {r.status: r.n for r in rows}
        due = conn.execute(
            text("""
            SELECT MIN(next_attempt_at) FROM notification_outbox
            WHERE status IN ('PENDING','RETRY','DISABLED')
        """)
        ).scalar_one()
        return DeliveryHealth(states=states, oldest_due_at=due)


def _reap_exhausted(conn, limit):
    exhausted = (
        conn.execute(
            text("""
        SELECT id,notification_id FROM notification_outbox WHERE status='LEASED'
          AND lease_expires_at<NOW() AND attempt_count>=max_attempts
        ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT :limit
    """),
            {"limit": limit},
        )
        .mappings()
        .all()
    )
    for row in exhausted:
        conn.execute(
            text("""
            UPDATE notification_outbox SET status='DEAD',last_error_code='LEASE_EXHAUSTED',
              lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL WHERE id=:id
        """),
            {"id": row["id"]},
        )
        _push(conn, row["notification_id"], "FAILED")
    return len(exhausted)
