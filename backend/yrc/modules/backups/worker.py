"""Independent executor:python -m yrc.modules.backups.worker --once/--health."""

import argparse
import json
import secrets
import signal
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from yrc.core.config import get_settings
from yrc.core.db import get_engine
from yrc.modules.backups import crypto, jobs
from yrc.modules.backups.pgtools import BackupFailure, PgDump, PgStagingRestore
from yrc.modules.backups.service import backup_log
from yrc.modules.backups.storage import LocalBackupStorage, S3BackupStorage
from yrc.modules.files.storage import LocalStorage


@dataclass
class Runtime:
    dumper: object
    restorer: object | None
    store: object
    key: bytes = field(repr=False)
    key_id: str
    work_root: Path
    settings: object = field(repr=False)


def configured_runtime(settings):
    if not settings.backup_enabled:
        return None
    if settings.backup_source_database_url is None or settings.backup_encryption_key is None:
        raise BackupFailure("CONFIG_ERROR")
    source = make_url(settings.backup_source_database_url.get_secret_value())
    metadata = make_url(settings.database_url)
    if settings.environment == "production":
        if source.username == metadata.username or settings.backup_storage_backend != "s3":
            raise BackupFailure("CONFIG_ERROR")
        if settings.backup_s3_bucket == settings.s3_bucket:
            raise BackupFailure("CONFIG_ERROR")
        for url in [source]:
            if (
                url.host not in {"127.0.0.1", "localhost", "::1"}
                and url.query.get("sslmode") != "verify-full"
            ):
                raise BackupFailure("CONFIG_ERROR")
        if settings.backup_s3_endpoint and any(
            host in settings.backup_s3_endpoint for host in ("127.0.0.1", "localhost", "[::1]")
        ):
            raise BackupFailure("CONFIG_ERROR")
        # Source credentials are read-only in production,not merely a renamed writer.
        check = create_engine(source, hide_parameters=True, connect_args={"connect_timeout": 5})
        try:
            with check.connect() as conn:
                writable = conn.execute(
                    text("""SELECT COALESCE(bool_or(has_table_privilege(current_user,
                  c.oid,'INSERT,UPDATE,DELETE,TRUNCATE')),FALSE) FROM pg_class c JOIN pg_namespace n
                  ON n.oid=c.relnamespace WHERE n.nspname=:schema AND c.relkind IN ('r','p')"""),
                    {"schema": settings.backup_schema},
                ).scalar_one()
                if writable:
                    raise BackupFailure("CONFIG_ERROR")
        finally:
            check.dispose()
    key = crypto.key_bytes(settings.backup_encryption_key.get_secret_value())
    root = LocalStorage(settings.backup_work_root).root
    store = (
        S3BackupStorage(settings)
        if settings.backup_storage_backend == "s3"
        else LocalBackupStorage(settings.backup_private_storage_root)
    )
    dumper = PgDump(
        source, settings.backup_schema, settings.backup_timeout_seconds, settings.backup_max_bytes
    )
    restorer = None
    if settings.restore_staging_database_url:
        target = make_url(settings.restore_staging_database_url.get_secret_value())
        if target.database == metadata.database:
            raise BackupFailure("UNSAFE_TARGET")
        if settings.environment == "production" and (
            target.username in {source.username, metadata.username}
            or (
                target.host not in {"127.0.0.1", "localhost", "::1"}
                and target.query.get("sslmode") != "verify-full"
            )
        ):
            raise BackupFailure("CONFIG_ERROR")
        restorer = PgStagingRestore(
            source,
            target,
            settings.backup_schema,
            settings.backup_timeout_seconds,
            production=settings.environment == "production",
        )
    return Runtime(dumper, restorer, store, key, settings.backup_encryption_key_id, root, settings)


def process_backup(engine, runtime, owner=None):
    owner = owner or uuid4()
    job = jobs.claim_backup(engine, owner, runtime.settings)
    if job is None:
        return False
    jobs.heartbeat(engine, owner, "BUSY")
    try:
        with (
            jobs.Pulse(engine, "backup_runs", job, runtime.settings, owner) as pulse,
            tempfile.TemporaryDirectory(prefix="backup-", dir=runtime.work_root) as work,
        ):
            work = Path(work)
            revision, schema = runtime.dumper.dump(work / "source.dump", pulse.valid)
            sha, size = crypto.encrypt_file(work / "source.dump", work / "encrypted", runtime.key)
            if not pulse.valid():
                raise BackupFailure("LEASE_LOST")
            key = secrets.token_hex(32)
            runtime.store.put_file(key, work / "encrypted")
            # Object remains private after every error/uncertain commit;never compensate-delete.
            runtime.store.get_file(key, work / "roundtrip", runtime.settings.backup_max_bytes + 36)
            if crypto.digest(work / "roundtrip") != (sha, size):
                raise BackupFailure("INTEGRITY_FAILED")
            crypto.decrypt_file(work / "roundtrip", work / "verified.dump", runtime.key)
            if crypto.digest(work / "verified.dump") != crypto.digest(work / "source.dump"):
                raise BackupFailure("INTEGRITY_FAILED")
            if not pulse.valid():
                raise BackupFailure("LEASE_LOST")
            jobs.complete_backup(
                engine,
                job,
                {
                    "key": key,
                    "sha": sha,
                    "size": size,
                    "backend": runtime.store.backend,
                    "namespace": runtime.store.namespace,
                    "key_id": runtime.key_id,
                    "revision": revision,
                    "schema": schema,
                },
            )
    except Exception as exc:
        code = exc.code if isinstance(exc, BackupFailure) else "OPERATION_FAILED"
        jobs.fail_backup(engine, job, code)
    finally:
        jobs.heartbeat(engine, owner, "READY")
    return True


def process_restore(engine, runtime, owner=None):
    if runtime.restorer is None:
        return False
    owner = owner or uuid4()
    with jobs.staging_lock(engine) as locked:
        if not locked:
            return False
        job = jobs.claim_restore(engine, owner, runtime.settings)
        if job is None:
            return False
        jobs.heartbeat(engine, owner, "BUSY")
        try:
            with engine.connect() as conn:
                source = (
                    conn.execute(
                        text("SELECT * FROM backup_runs WHERE id=:id"), {"id": job["backup_run_id"]}
                    )
                    .mappings()
                    .one()
                )
            if (
                source["storage_backend"] != runtime.store.backend
                or source["storage_namespace"] != runtime.store.namespace
            ):
                raise BackupFailure("STORAGE_PROFILE_MISMATCH")
            if source["encryption_key_id"] != runtime.key_id:
                raise BackupFailure("KEY_UNAVAILABLE")
            if source["source_schema"] != runtime.restorer.schema:
                raise BackupFailure("UNSAFE_TARGET")
            job = {**job, "source_revision": source["source_revision"]}
            with (
                jobs.Pulse(engine, "restore_logs", job, runtime.settings, owner) as pulse,
                tempfile.TemporaryDirectory(prefix="restore-", dir=runtime.work_root) as work,
            ):
                work = Path(work)
                runtime.store.get_file(
                    source["storage_key"],
                    work / "encrypted",
                    runtime.settings.backup_max_bytes + 36,
                )
                if crypto.digest(work / "encrypted") != (
                    source["checksum_sha256"],
                    source["size_bytes"],
                ):
                    raise BackupFailure("INTEGRITY_FAILED")
                crypto.decrypt_file(work / "encrypted", work / "source.dump", runtime.key)
                if not pulse.valid():
                    raise BackupFailure("LEASE_LOST")
                result = runtime.restorer.stage(
                    work / "source.dump", pulse.valid, expected_revision=source["source_revision"]
                )
                if not pulse.valid():
                    raise BackupFailure("LEASE_LOST")
                jobs.complete_restore(engine, job, result)
        except Exception as exc:
            code = exc.code if isinstance(exc, BackupFailure) else "STAGING_OUTCOME_UNKNOWN"
            jobs.fail_restore(engine, job, code)
        finally:
            jobs.heartbeat(engine, owner, "READY")
        return True


def retention(engine, runtime, now=None):
    days = runtime.settings.backup_retention_days
    if days is None:
        return False
    # Commit non-restorable retirement state before any external deletion.
    with engine.begin() as conn:
        old = (
            conn.execute(
                text("""SELECT * FROM backup_runs b WHERE NOT is_legacy
          AND storage_backend=:backend AND storage_namespace=:namespace AND (
            status='RETIRING' OR (status='SUCCEEDED' AND completed_at<:cutoff
              AND NOT EXISTS(SELECT 1 FROM restore_logs r WHERE
               (r.backup_run_id=b.id OR r.pre_backup_run_id=b.id)
               AND r.status IN ('REQUESTED','APPROVED','PRE_BACKUP','RUNNING'))))
          ORDER BY completed_at,id FOR UPDATE SKIP LOCKED LIMIT 1"""),
                {
                    "backend": runtime.store.backend,
                    "namespace": runtime.store.namespace,
                    "cutoff": (now or datetime.now(UTC)) - timedelta(days=days),
                },
            )
            .mappings()
            .first()
        )
        if old is None:
            return False
        if old["status"] == "SUCCEEDED":
            old = (
                conn.execute(
                    text("UPDATE backup_runs SET status='RETIRING' WHERE id=:id RETURNING *"),
                    {"id": old["id"]},
                )
                .mappings()
                .one()
            )
            backup_log(conn, old, "RETIRING", old="SUCCEEDED")
    # A commit exception exits above without deletion. No negative-query inference.
    runtime.store.delete(old["storage_key"])
    with engine.begin() as conn:
        row = (
            conn.execute(
                text(
                    "UPDATE backup_runs SET status='RETIRED',retired_at=NOW() "
                    "WHERE id=:id AND status='RETIRING' RETURNING *"
                ),
                {"id": old["id"]},
            )
            .mappings()
            .first()
        )
        if row:
            backup_log(conn, row, "RETIRED", old="RETIRING")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--health", action="store_true")
    args = parser.parse_args()
    settings, engine = get_settings(), get_engine()
    owner = uuid4()
    try:
        runtime = configured_runtime(settings)
    except Exception:
        jobs.heartbeat(engine, owner, "CONFIG_ERROR", "CONFIG_ERROR")
        print('{"backup_worker":"CONFIG_ERROR"}', flush=True)
        raise SystemExit(2) from None
    if runtime is None:
        jobs.heartbeat(engine, owner, "DISABLED")
        print('{"backup_worker":"DISABLED","execution_performed":false}', flush=True)
        return
    if args.health:
        jobs.heartbeat(engine, owner, "READY")
        print(
            json.dumps(
                {
                    "backup_worker": "configured",
                    "staging_configured": runtime.restorer is not None,
                    "storage_backend": runtime.store.backend,
                }
            )
        )
        return
    stopping = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    while not stopping.is_set():
        try:
            jobs.heartbeat(engine, owner, "READY")
            scheduled = jobs.schedule(engine, settings)
            restored = process_restore(engine, runtime, owner)
            backed_up = process_backup(engine, runtime, owner)
            retired = retention(engine, runtime)
            worked = scheduled or restored or backed_up or retired
        except Exception:
            jobs.heartbeat(engine, owner, "CONFIG_ERROR", "WORKER_UNAVAILABLE")
            print('{"backup_worker":"retrying","code":"WORKER_UNAVAILABLE"}', flush=True)
            if args.once:
                raise SystemExit(1) from None
            stopping.wait(5)
            continue
        if args.once:
            break
        if not worked:
            stopping.wait(2)


if __name__ == "__main__":
    main()
