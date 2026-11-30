"""Fenced SQL jobs;network/subprocess work happens after claim commits."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import text

from yrc.modules.access.accounts import authority_for_user
from yrc.modules.backups.pgtools import BackupFailure
from yrc.modules.backups.service import backup_log, enqueue, prebackup, restore_log
from yrc.modules.notifications.delivery import retry_delay


def heartbeat(engine, owner, state, code=None):
    with engine.begin() as conn:
        conn.execute(
            text("""INSERT INTO backup_worker_health(worker_id,state,safe_error_code)
          VALUES (:id,:state,:code) ON CONFLICT(worker_id) DO UPDATE SET last_seen_at=NOW(),
          state=EXCLUDED.state,safe_error_code=EXCLUDED.safe_error_code"""),
            {"id": owner, "state": state, "code": code},
        )


def recover_backups(conn, limit):
    rows = (
        conn.execute(
            text("""SELECT * FROM backup_runs WHERE NOT is_legacy AND status='RUNNING'
      AND lease_expires_at<NOW() ORDER BY queued_at,id FOR UPDATE SKIP LOCKED LIMIT :limit"""),
            {"limit": limit},
        )
        .mappings()
        .all()
    )
    for old in rows:
        failed = old["attempt_count"] >= old["max_attempts"]
        row = (
            conn.execute(
                text("""UPDATE backup_runs SET status=:state,lease_owner=NULL,lease_token=NULL,
          lease_expires_at=NULL,safe_error_code='LEASE_EXHAUSTED',next_attempt_at=NOW(),
          completed_at=CASE WHEN :failed THEN NOW() ELSE NULL END WHERE id=:id RETURNING *"""),
                {"id": old["id"], "state": "FAILED" if failed else "QUEUED", "failed": failed},
            )
            .mappings()
            .one()
        )
        backup_log(conn, row, "RECOVERED", old="RUNNING")


def claim_backup(engine, owner, settings):
    with engine.begin() as conn:
        recover_backups(conn, 10)
        old = (
            conn.execute(
                text("""SELECT * FROM backup_runs WHERE NOT is_legacy AND status='QUEUED'
          AND next_attempt_at<=NOW() ORDER BY (backup_type='PRE_RESTORE') DESC,queued_at,id
          FOR UPDATE SKIP LOCKED LIMIT 1""")
            )
            .mappings()
            .first()
        )
        if old is None:
            return None
        row = (
            conn.execute(
                text("""UPDATE backup_runs SET status='RUNNING',started_at=NOW(),
          lease_owner=:owner,lease_token=:token,lease_expires_at=NOW()+make_interval(secs=>:seconds),
          attempt_count=attempt_count+1,
          max_attempts=CASE WHEN attempt_count=0 THEN :max ELSE max_attempts END
          WHERE id=:id RETURNING *"""),
                {
                    "id": old["id"],
                    "owner": owner,
                    "token": uuid4(),
                    "seconds": settings.backup_lease_seconds,
                    "max": settings.backup_max_attempts,
                },
            )
            .mappings()
            .one()
        )
        backup_log(conn, row, "CLAIMED", old=old["status"])
        return row


def renew(engine, table, job, seconds):
    if table not in {"backup_runs", "restore_logs"}:
        raise ValueError("Unknown job table")
    with engine.begin() as conn:
        return (
            conn.execute(
                text(f"""UPDATE {table} SET lease_expires_at=NOW()+make_interval(secs=>:seconds)
          WHERE id=:id AND status='RUNNING' AND lease_token=:token AND lease_expires_at>NOW()
          RETURNING id"""),
                {"id": job["id"], "token": job["lease_token"], "seconds": seconds},
            ).scalar_one_or_none()
            is not None
        )


class Pulse:
    def __init__(self, engine, table, job, settings, owner):
        self.engine, self.table, self.job, self.settings, self.owner = (
            engine,
            table,
            job,
            settings,
            owner,
        )
        self.stop, self.lost = Event(), Event()
        self.thread = Thread(target=self.run, daemon=True)

    def run(self):
        while not self.stop.wait(min(5, self.settings.backup_lease_seconds / 3)):
            try:
                if not renew(self.engine, self.table, self.job, self.settings.backup_lease_seconds):
                    self.lost.set()
                    return
                heartbeat(self.engine, self.owner, "BUSY")
            except Exception:
                self.lost.set()
                return

    def valid(self):
        return not self.lost.is_set()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join(timeout=2)


def complete_backup(engine, job, metadata):
    with engine.begin() as conn:
        row = (
            conn.execute(
                text("""UPDATE backup_runs SET status='SUCCEEDED',completed_at=NOW(),
          storage_key=:key,checksum_sha256=:sha,size_bytes=:size,storage_backend=:backend,
          storage_namespace=:namespace,
          encryption_algorithm='AES256_GCM',encryption_key_id=:key_id,verified_at=NOW(),
          source_revision=:revision,source_schema=:schema,safe_error_code=NULL,
          lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL
          WHERE id=:id AND status='RUNNING' AND lease_token=:token AND lease_expires_at>NOW()
          RETURNING *"""),
                {**metadata, "id": job["id"], "token": job["lease_token"]},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise BackupFailure("LEASE_LOST")
        backup_log(conn, row, "SUCCEEDED", old="RUNNING")


def fail_backup(engine, job, code):
    with engine.begin() as conn:
        failed = job["attempt_count"] >= job["max_attempts"]
        row = (
            conn.execute(
                text("""UPDATE backup_runs SET status=:status,safe_error_code=:code,
          completed_at=CASE WHEN :failed THEN NOW() ELSE NULL END,
          next_attempt_at=NOW()+make_interval(secs=>:seconds),lease_owner=NULL,lease_token=NULL,
          lease_expires_at=NULL WHERE id=:id AND status='RUNNING' AND lease_token=:token
          AND lease_expires_at>NOW() RETURNING *"""),
                {
                    "id": job["id"],
                    "token": job["lease_token"],
                    "status": "FAILED" if failed else "QUEUED",
                    "failed": failed,
                    "code": code,
                    "seconds": retry_delay(job["attempt_count"]),
                },
            )
            .mappings()
            .first()
        )
        if row:
            backup_log(conn, row, "FAILED" if failed else "RETRY", old="RUNNING")


def restore_authority(conn, row):
    users = [
        authority_for_user(conn, row[k]) for k in ["initiated_by_user_id", "approved_by_user_id"]
    ]
    return row["initiated_by_user_id"] != row["approved_by_user_id"] and all(
        u is not None and u.role == "Super Admin" and u.can("backup.manage") for u in users
    )


def block_restore(conn, old, code, status="BLOCKED"):
    row = (
        conn.execute(
            text("""UPDATE restore_logs SET status=:status,safe_error_code=:code,
      completed_at=NOW(),lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL
      WHERE id=:id RETURNING *"""),
            {"id": old["id"], "code": code, "status": status},
        )
        .mappings()
        .one()
    )
    restore_log(conn, row, status, old=old["status"])


@contextmanager
def staging_lock(engine):
    conn = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    locked = False
    try:
        locked = conn.execute(
            text("SELECT pg_try_advisory_lock(hashtextextended('yrc_fixed_staging',0))")
        ).scalar_one()
        yield locked
    finally:
        if locked:
            try:
                conn.execute(
                    text("SELECT pg_advisory_unlock(hashtextextended('yrc_fixed_staging',0))")
                )
            except Exception:
                conn.invalidate()
        conn.close()


def claim_restore(engine, owner, settings):
    with engine.begin() as conn:
        # Never re-run a restore after unknown external outcome. Preserve staging for inspection.
        expired = (
            conn.execute(
                text("""SELECT * FROM restore_logs WHERE NOT is_legacy AND status='RUNNING'
          AND lease_expires_at<NOW() FOR UPDATE SKIP LOCKED LIMIT 10""")
            )
            .mappings()
            .all()
        )
        for old in expired:
            block_restore(conn, old, "STAGING_OUTCOME_UNKNOWN")
        old = (
            conn.execute(
                text("""SELECT * FROM restore_logs WHERE NOT is_legacy
          AND status IN ('APPROVED','PRE_BACKUP') ORDER BY created_at,id
          FOR UPDATE SKIP LOCKED LIMIT 1""")
            )
            .mappings()
            .first()
        )
        if old is None:
            return None
        if not restore_authority(conn, old):
            block_restore(conn, old, "AUTHORITY_REVOKED")
            return None
        if old["status"] == "APPROVED":
            prebackup(conn, old)
            return None
        backup = conn.execute(
            text("SELECT status FROM backup_runs WHERE id=:id"), {"id": old["pre_backup_run_id"]}
        ).scalar_one()
        if backup == "FAILED":
            block_restore(conn, old, "PRE_BACKUP_FAILED", status="FAILED")
            return None
        if backup != "SUCCEEDED":
            return None
        row = (
            conn.execute(
                text("""UPDATE restore_logs SET status='RUNNING',started_at=NOW(),
          lease_owner=:owner,lease_token=:token,lease_expires_at=NOW()+make_interval(secs=>:seconds)
          WHERE id=:id RETURNING *"""),
                {
                    "id": old["id"],
                    "owner": owner,
                    "token": uuid4(),
                    "seconds": settings.backup_lease_seconds,
                },
            )
            .mappings()
            .one()
        )
        restore_log(conn, row, "CLAIMED", old=old["status"])
        return row


def complete_restore(engine, job, result):
    with engine.begin() as conn:
        row = (
            conn.execute(
                text("""UPDATE restore_logs SET status='STAGED',staging_verified_at=NOW(),
          completed_at=NOW(),validated_revision=:revision,source_revision=:source,
          staging_checks=CAST(:checks AS jsonb),
          safe_error_code=NULL,lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL
          WHERE id=:id AND status='RUNNING' AND lease_token=:token AND lease_expires_at>NOW()
          RETURNING *"""),
                {
                    "id": job["id"],
                    "token": job["lease_token"],
                    "revision": result.revision,
                    "checks": json.dumps(result.health),
                    "source": job["source_revision"],
                },
            )
            .mappings()
            .first()
        )
        if row is None:
            raise BackupFailure("LEASE_LOST")
        restore_log(conn, row, "STAGED", old="RUNNING")


def fail_restore(engine, job, code):
    with engine.begin() as conn:
        row = (
            conn.execute(
                text("""SELECT * FROM restore_logs WHERE id=:id AND status='RUNNING'
           AND lease_token=:token AND lease_expires_at>NOW() FOR UPDATE"""),
                {"id": job["id"], "token": job["lease_token"]},
            )
            .mappings()
            .first()
        )
        if row:
            block_restore(conn, row, code)


def schedule(engine, settings, now=None):
    if settings.backup_schedule_hours is None:
        return False
    with engine.begin() as conn:
        conn.execute(
            text("""INSERT INTO backup_schedules(name,interval_hours,next_due_at,retention_days)
          VALUES ('organization',:hours,NOW(),:days) ON CONFLICT(name) DO UPDATE SET
          interval_hours=EXCLUDED.interval_hours,retention_days=EXCLUDED.retention_days,enabled=TRUE"""),
            {"hours": settings.backup_schedule_hours, "days": settings.backup_retention_days},
        )
        entry = (
            conn.execute(
                text(
                    "SELECT * FROM backup_schedules WHERE name='organization' AND enabled "
                    "AND next_due_at<=:now FOR UPDATE SKIP LOCKED"
                ),
                {"now": now or datetime.now(UTC)},
            )
            .mappings()
            .first()
        )
        if entry is None:
            return False
        enqueue(conn, "SCHEDULED", uuid4())
        conn.execute(
            text(
                "UPDATE backup_schedules SET next_due_at=:next,updated_at=NOW() "
                "WHERE name='organization'"
            ),
            {"next": (now or datetime.now(UTC)) + timedelta(hours=entry["interval_hours"])},
        )
        return True
