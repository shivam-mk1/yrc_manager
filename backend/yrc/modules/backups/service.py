from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import text

from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.backups.contracts import (
    Backup,
    BackupActivity,
    BackupHistoryPage,
    BackupPage,
    Restore,
    RestoreActivity,
    RestoreHistoryPage,
    RestorePage,
    WorkerHealth,
)


def admin(actor):
    if actor.role != "Super Admin" or not actor.can("backup.manage"):
        raise ServiceError(403, "Super Admin recovery authority required")


def view(actor):
    if not actor.can("backup.view"):
        raise ServiceError(403, "Permission denied")


def backup_log(conn, row, event, actor_id=None, old=None):
    conn.execute(
        text("""INSERT INTO backup_activity(backup_run_id,actor_user_id,event_type,
      old_status,new_status,version,safe_error_code)
      VALUES (:id,:actor,:event,:old,:new,:version,:code)"""),
        {
            "id": row["id"],
            "actor": actor_id,
            "event": event,
            "old": old,
            "new": row["status"],
            "version": row["version"],
            "code": row["safe_error_code"],
        },
    )
    append_audit(
        conn,
        actor_id,
        "backups." + event.lower(),
        "backup",
        row["id"],
        {"version": row["version"], "status": row["status"]},
    )


def restore_log(conn, row, event, actor_id=None, old=None):
    conn.execute(
        text("""INSERT INTO restore_activity(restore_id,actor_user_id,event_type,
      old_status,new_status,version,safe_error_code)
      VALUES (:id,:actor,:event,:old,:new,:version,:code)"""),
        {
            "id": row["id"],
            "actor": actor_id,
            "event": event,
            "old": old,
            "new": row["status"],
            "version": row["version"],
            "code": row["safe_error_code"],
        },
    )
    append_audit(
        conn,
        actor_id,
        "restores." + event.lower(),
        "restore",
        row["id"],
        {"version": row["version"], "status": row["status"]},
    )


def enqueue(conn, kind, key, actor_id=None, restore_id=None):
    previous = (
        conn.execute(text("SELECT * FROM backup_runs WHERE request_key=:key"), {"key": key})
        .mappings()
        .first()
    )
    if previous:
        if (
            previous["backup_type"] != kind
            or previous["triggered_by_user_id"] != actor_id
            or previous["restore_request_id"] != restore_id
        ):
            raise ServiceError(409, "Idempotency key conflicts with another operation")
        return previous
    row = (
        conn.execute(
            text("""INSERT INTO backup_runs(backup_type,status,request_key,
       triggered_by_user_id,restore_request_id) VALUES (:kind,'QUEUED',:key,:actor,:restore)
       RETURNING *"""),
            {"kind": kind, "key": key, "actor": actor_id, "restore": restore_id},
        )
        .mappings()
        .one()
    )
    backup_log(conn, row, "REQUESTED", actor_id)
    return row


def request_backup(engine, actor, data):
    admin(actor)
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('backup_requests',0))"))
        return Backup(**enqueue(conn, "MANUAL", data.idempotency_key, actor.user_id))


def backups(engine, actor, limit, offset, status=None):
    view(actor)
    with engine.connect() as conn:
        rows = conn.execute(
            text("""SELECT * FROM backup_runs
          WHERE (CAST(:state AS text) IS NULL OR status=:state)
          ORDER BY COALESCE(queued_at,started_at) DESC,id LIMIT :limit OFFSET :offset"""),
            {"state": status, "limit": limit, "offset": offset},
        ).mappings()
        return BackupPage(items=[Backup(**r) for r in rows], limit=limit, offset=offset)


def backup_detail(engine, actor, backup_id):
    view(actor)
    with engine.connect() as conn:
        row = (
            conn.execute(text("SELECT * FROM backup_runs WHERE id=:id"), {"id": backup_id})
            .mappings()
            .first()
        )
        if row is None:
            raise ServiceError(404, "Backup not found")
        return Backup(**row)


def request_restore(engine, actor, data):
    admin(actor)
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('restore_requests',0))"))
        previous = (
            conn.execute(
                text("SELECT * FROM restore_logs WHERE request_key=:key"),
                {"key": data.idempotency_key},
            )
            .mappings()
            .first()
        )
        if previous:
            if (
                previous["initiated_by_user_id"] != actor.user_id
                or previous["backup_run_id"] != data.backup_run_id
                or previous["reason"] != data.reason
            ):
                raise ServiceError(409, "Idempotency key conflict")
            return Restore(**previous)
        source = (
            conn.execute(
                text("SELECT * FROM backup_runs WHERE id=:id FOR SHARE"), {"id": data.backup_run_id}
            )
            .mappings()
            .first()
        )
        if source is None:
            raise ServiceError(404, "Backup not found")
        if (
            source["status"] != "SUCCEEDED"
            or source["verified_at"] is None
            or source["encryption_algorithm"] != "AES256_GCM"
        ):
            raise ServiceError(409, "Verified encrypted backup required")
        row = (
            conn.execute(
                text("""INSERT INTO restore_logs(backup_run_id,initiated_by_user_id,status,
          reason,request_key) VALUES (:backup,:actor,'REQUESTED',:reason,:key) RETURNING *"""),
                {
                    "backup": source["id"],
                    "actor": actor.user_id,
                    "reason": data.reason,
                    "key": data.idempotency_key,
                },
            )
            .mappings()
            .one()
        )
        restore_log(conn, row, "REQUESTED", actor.user_id)
        return Restore(**row)


def decide_restore(engine, actor, restore_id, data):
    admin(actor)
    with engine.begin() as conn:
        before = conn.execute(
            text("SELECT backup_run_id FROM restore_logs WHERE id=:id"), {"id": restore_id}
        ).scalar_one_or_none()
        if before is None:
            raise ServiceError(404, "Restore request not found")
        conn.execute(
            text("SELECT id FROM backup_runs WHERE id=:id FOR SHARE"), {"id": before}
        ).scalar_one()
        old = (
            conn.execute(
                text("SELECT * FROM restore_logs WHERE id=:id FOR UPDATE"), {"id": restore_id}
            )
            .mappings()
            .one()
        )
        if old["initiated_by_user_id"] == actor.user_id:
            raise ServiceError(403, "A distinct Super Admin must decide this restore")
        if old["version"] != data.version or old["status"] != "REQUESTED":
            raise ServiceError(409, "Restore version/state conflict")
        status = "APPROVED" if data.decision == "APPROVE" else "REJECTED"
        row = (
            conn.execute(
                text("""UPDATE restore_logs SET status=:status,approved_by_user_id=:actor,
           approved_at=NOW(),approval_reason=:reason WHERE id=:id RETURNING *"""),
                {"id": restore_id, "status": status, "actor": actor.user_id, "reason": data.reason},
            )
            .mappings()
            .one()
        )
        restore_log(conn, row, status, actor.user_id, old["status"])
        return Restore(**row)


def restores(engine, actor, limit, offset):
    admin(actor)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT * FROM restore_logs ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset"
            ),
            {"limit": limit, "offset": offset},
        ).mappings()
        return RestorePage(items=[Restore(**r) for r in rows], limit=limit, offset=offset)


def restore_detail(engine, actor, restore_id):
    admin(actor)
    with engine.connect() as conn:
        row = (
            conn.execute(text("SELECT * FROM restore_logs WHERE id=:id"), {"id": restore_id})
            .mappings()
            .first()
        )
        if row is None:
            raise ServiceError(404, "Restore request not found")
        return Restore(**row)


def history(engine, actor, entity_id, limit, offset, *, restore=False):
    if restore:
        restore_detail(engine, actor, entity_id)
    else:
        backup_detail(engine, actor, entity_id)
    table, column = (
        ("restore_activity", "restore_id") if restore else ("backup_activity", "backup_run_id")
    )
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                f"SELECT * FROM {table} WHERE {column}=:id ORDER BY id DESC "
                "LIMIT :limit OFFSET :offset"
            ),
            {"id": entity_id, "limit": limit, "offset": offset},
        ).mappings()
        if restore:
            return RestoreHistoryPage(
                items=[RestoreActivity(**r) for r in rows], limit=limit, offset=offset
            )
        return BackupHistoryPage(
            items=[BackupActivity(**r) for r in rows], limit=limit, offset=offset
        )


def health(engine, actor):
    view(actor)
    with engine.connect() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT state,last_seen_at,safe_error_code FROM backup_worker_health "
                    "ORDER BY last_seen_at DESC LIMIT 1"
                )
            )
            .mappings()
            .first()
        )
        if row and row["last_seen_at"] < datetime.now(UTC) - timedelta(seconds=60):
            return WorkerHealth(
                state="STALE", last_seen_at=row["last_seen_at"], safe_error_code=None
            )
        return (
            WorkerHealth(**row)
            if row
            else WorkerHealth(state="NOT_OBSERVED", last_seen_at=None, safe_error_code=None)
        )


def prebackup(conn, restore):
    backup = enqueue(conn, "PRE_RESTORE", uuid4(), restore["initiated_by_user_id"], restore["id"])
    row = (
        conn.execute(
            text(
                "UPDATE restore_logs SET status='PRE_BACKUP',pre_backup_run_id=:backup "
                "WHERE id=:id RETURNING *"
            ),
            {"id": restore["id"], "backup": backup["id"]},
        )
        .mappings()
        .one()
    )
    restore_log(conn, row, "PRE_BACKUP", old=restore["status"])
    return row
