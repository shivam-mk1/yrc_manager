"""Durable SQL-only scheduling; locks release on crash,fanout commits once."""

from sqlalchemy import text

from yrc.core.errors import ServiceError
from yrc.modules.access.accounts import authority_for_user
from yrc.modules.notices.service import log, publish_locked
from yrc.modules.notifications.delivery import retry_delay


def tick(engine, limit=5):
    if not 1 <= limit <= 25:
        raise ValueError("Bounded scheduler batch required")
    processed = 0
    for _ in range(limit):
        with engine.begin() as conn:
            notice = conn.execute(
                text("""SELECT * FROM notices WHERE
              (state='SCHEDULED' AND ((NOT publish_blocked AND publish_at<=NOW()
                AND next_publish_attempt_at<=NOW()) OR expires_at<=NOW()))
              OR (state='PUBLISHED' AND expires_at<=NOW())
              ORDER BY COALESCE(publish_at,expires_at),id FOR UPDATE SKIP LOCKED LIMIT 1""")
            )
            notice = notice.mappings().first()
            if notice is None:
                break
            expired = conn.execute(
                text(
                    "SELECT expires_at IS NOT NULL AND expires_at<=NOW() FROM notices WHERE id=:id"
                ),
                {"id": notice["id"]},
            ).scalar_one()
            if expired:
                saved = (
                    conn.execute(
                        text(
                            "UPDATE notices SET state='EXPIRED',is_published=FALSE,"
                            "publish_blocked=FALSE WHERE id=:id RETURNING *"
                        ),
                        {"id": notice["id"]},
                    )
                    .mappings()
                    .one()
                )
                log(conn, None, saved, "EXPIRED", notice)
            else:
                try:
                    with conn.begin_nested():
                        authority = authority_for_user(conn, notice["scheduled_by_user_id"])
                        domain_active = (
                            notice["domain_id"] is None
                            or conn.execute(
                                text("SELECT is_active FROM domains WHERE id=:id FOR SHARE"),
                                {"id": notice["domain_id"]},
                            ).scalar_one()
                        )
                        if (
                            authority is None
                            or not authority.can("notices.manage")
                            or not authority.manages_domain(notice["domain_id"])
                            or not domain_active
                        ):
                            raise ServiceError(403, "Scheduled publication authority revoked")
                        publish_locked(conn, None, notice)
                except Exception as exc:
                    # Savepoint rollback removes every partial snapshot/outbox/history write.
                    # DB outage propagates if safe retry metadata cannot itself commit.
                    attempt = notice["publish_attempt_count"] + 1
                    code = (
                        "AUTHORITY_REVOKED"
                        if isinstance(exc, ServiceError) and exc.status == 403
                        else "NO_RECIPIENTS"
                        if isinstance(exc, ServiceError) and exc.status == 422
                        else "PUBLISH_FAILED"
                    )
                    saved = (
                        conn.execute(
                            text("""UPDATE notices SET publish_attempt_count=:attempt,
                      last_publish_error=:code,publish_blocked=:blocked,
                      next_publish_attempt_at=NOW()+make_interval(secs=>:seconds)
                      WHERE id=:id RETURNING *"""),
                            {
                                "id": notice["id"],
                                "attempt": attempt,
                                "code": code,
                                "blocked": code == "AUTHORITY_REVOKED"
                                or attempt >= notice["publish_max_attempts"],
                                "seconds": retry_delay(attempt),
                            },
                        )
                        .mappings()
                        .one()
                    )
                    log(conn, None, saved, "PUBLISH_RETRY", notice)
            processed += 1
    return processed
