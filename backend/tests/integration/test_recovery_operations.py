import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from alembic import command
from donation_support import auth, scalar
from migration_support import previous_revision
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from yrc.core.config import get_settings
from yrc.core.db import SCHEMA_REVISION
from yrc.modules.backups import crypto, jobs, worker
from yrc.modules.backups.pgtools import BackupFailure, PgDump, PgStagingRestore
from yrc.modules.backups.storage import LocalBackupStorage
from yrc.modules.files.storage import LocalStorage

pytestmark = pytest.mark.integration


@pytest.fixture
def runtime(api, tmp_path, request):
    schema = scalar(api, "SELECT current_schema()")
    target_url = request.config._yrc_staging_url
    assert target_url and make_url(target_url).database != api["engine"].url.database
    target = create_engine(target_url, hide_parameters=True)
    with target.connect() as conn:
        assert not conn.execute(
            text("SELECT 1 FROM pg_namespace WHERE nspname=:s"), {"s": schema}
        ).scalar_one_or_none()
    settings = get_settings().model_copy(
        update={"backup_max_attempts": 1, "backup_timeout_seconds": 40}
    )
    result = worker.Runtime(
        PgDump(api["engine"].url, schema, 40),
        PgStagingRestore(api["engine"].url, target_url, schema, 40, False),
        LocalBackupStorage(str(tmp_path / "backups")),
        os.urandom(32),
        "test-key",
        LocalStorage(str(tmp_path / "work")).root,
        settings,
    )
    try:
        yield result
    finally:
        with target.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        target.dispose()


def queued(api, **extra):
    response = api["client"].post(
        "/api/v1/backups",
        headers=auth(api, "Super Admin"),
        json={"idempotency_key": str(uuid4()), **extra},
    )
    assert response.status_code == 202, response.text
    return response.json()


def successful(api, runtime):
    backup = queued(api)
    assert worker.process_backup(api["engine"], runtime)
    response = api["client"].get("/api/v1/backups/" + backup["id"], headers=auth(api, "YRC Admin"))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "SUCCEEDED", response.text
    return response.json()


def second_admin(api):
    from yrc.cli import create_member

    with api["engine"].begin() as conn:
        identity = create_member(
            conn,
            name="Synthetic second administrator",
            email="second.admin@example.org",
            phone="+910000000099",
            role="Super Admin",
            password="synthetic-password",
        )
    response = api["client"].post(
        "/api/v1/auth/login",
        json={"email": "second.admin@example.org", "password": "synthetic-password"},
    )
    assert response.status_code == 200
    return identity, {"Authorization": "Bearer " + response.json()["access_token"]}


def restore_request(api, backup):
    response = api["client"].post(
        "/api/v1/restores",
        headers=auth(api, "Super Admin"),
        json={
            "idempotency_key": str(uuid4()),
            "backup_run_id": backup["id"],
            "reason": "Synthetic isolated recovery exercise",
        },
    )
    assert response.status_code == 202, response.text
    return response.json()


def approved(api, runtime):
    backup = successful(api, runtime)
    request = restore_request(api, backup)
    _, headers = second_admin(api)
    response = api["client"].post(
        f"/api/v1/restores/{request['id']}/decision",
        headers=headers,
        json={
            "version": request["version"],
            "decision": "APPROVE",
            "reason": "Approved synthetic staging exercise",
        },
    )
    assert response.status_code == 200, response.text
    return backup, response.json(), headers


def test_actual_encrypted_pg_dump_and_staged_restore_with_real_http(api, runtime):
    backup, request, _ = approved(api, runtime)
    assert backup["source_revision"] == SCHEMA_REVISION
    assert backup["encryption_algorithm"] == "AES256_GCM" and backup["verified_at"]
    assert not worker.process_restore(api["engine"], runtime)  # Creates durable pre-backup.
    assert scalar(api, "SELECT status FROM restore_logs") == "PRE_BACKUP"
    assert worker.process_backup(api["engine"], runtime)
    assert worker.process_restore(api["engine"], runtime)
    response = api["client"].get(
        "/api/v1/restores/" + request["id"], headers=auth(api, "Super Admin")
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "STAGED", result["safe_error_code"]
    assert result["staging_checks"] == {"live": 200, "ready": 200, "unauthenticated": 401}
    assert result["source_revision"] == result["validated_revision"] == SCHEMA_REVISION
    assert scalar(api, "SELECT COUNT(*) FROM users") == 6
    with create_engine(
        runtime.restorer.target_url,
        connect_args={"options": "-csearch_path=" + runtime.restorer.schema},
    ).connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM users")).scalar_one() == 5
        assert (
            c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
        )
    assert scalar(api, "SELECT COUNT(*) FROM backup_runs WHERE status='SUCCEEDED'") == 2
    assert scalar(api, "SELECT COUNT(*) FROM restore_activity WHERE event_type='STAGED'") == 1
    assert "storage_key" not in response.text and "database_url" not in response.text


def test_backup_permissions_idempotency_and_health(api):
    key = str(uuid4())
    for role in ("Volunteer", "Domain Lead", "Coordinator", "YRC Admin"):
        assert (
            api["client"]
            .post("/api/v1/backups", headers=auth(api, role), json={"idempotency_key": key})
            .status_code
            == 403
        )
    for _ in range(2):
        response = api["client"].post(
            "/api/v1/backups", headers=auth(api, "Super Admin"), json={"idempotency_key": key}
        )
        assert response.status_code == 202, response.text
    assert scalar(api, "SELECT COUNT(*) FROM backup_runs") == 1
    assert scalar(api, "SELECT COUNT(*) FROM backup_activity") == 1
    assert api["client"].get("/api/v1/backups", headers=auth(api)).status_code == 403
    assert api["client"].get("/api/v1/backups", headers=auth(api, "YRC Admin")).status_code == 200
    health = (
        api["client"].get("/api/v1/backups/worker-health", headers=auth(api, "Super Admin")).json()
    )
    assert health["state"] == "NOT_OBSERVED"
    jobs.heartbeat(api["engine"], uuid4(), "DISABLED")
    assert (
        api["client"]
        .get("/api/v1/backups/worker-health", headers=auth(api, "YRC Admin"))
        .json()["state"]
        == "DISABLED"
    )


def test_backup_concurrent_claim_expired_lease_recovery_and_fence(api, runtime):
    queued(api)
    settings = runtime.settings.model_copy(update={"backup_max_attempts": 2})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: jobs.claim_backup(api["engine"], uuid4(), settings), range(2))
        )
    assert sum(row is not None for row in results) == 1
    old = next(row for row in results if row)
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE backup_runs SET lease_expires_at=NOW()-INTERVAL '1 second'"))
    current = jobs.claim_backup(api["engine"], uuid4(), settings)
    assert current["lease_token"] != old["lease_token"] and current["attempt_count"] == 2
    assert not jobs.renew(api["engine"], "backup_runs", old, 30)
    with pytest.raises(BackupFailure, match="LEASE_LOST"):
        jobs.complete_backup(
            api["engine"],
            old,
            {
                "key": "a" * 64,
                "sha": "b" * 64,
                "size": 1,
                "backend": "local",
                "namespace": "c" * 64,
                "key_id": "test",
                "revision": "0013",
                "schema": runtime.dumper.schema,
            },
        )
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE backup_runs SET lease_expires_at=NOW()-INTERVAL '1 second'"))
    assert jobs.claim_backup(api["engine"], uuid4(), settings) is None
    assert scalar(api, "SELECT status FROM backup_runs") == "FAILED"


def test_backup_failed_tool_retains_safe_error_without_sensitive_exception(
    api, runtime, monkeypatch
):
    def failing(*args):
        raise RuntimeError("synthetic secret diagnostic must not escape")

    monkeypatch.setattr(runtime.dumper, "dump", failing)
    queued(api)
    assert worker.process_backup(api["engine"], runtime)
    response = api["client"].get("/api/v1/backups", headers=auth(api, "Super Admin"))
    assert response.json()["items"][0]["status"] == "FAILED"
    assert response.json()["items"][0]["safe_error_code"] == "OPERATION_FAILED"
    assert "secret diagnostic" not in response.text
    assert scalar(api, "SELECT COUNT(*) FROM backup_activity") == 3


def test_backup_success_ack_loss_never_deletes_committed_object(api, runtime, monkeypatch):
    original = jobs.complete_backup

    def lost_ack(*args):
        original(*args)
        raise ConnectionError("synthetic lost acknowledgement after actual commit")

    monkeypatch.setattr(jobs, "complete_backup", lost_ack)
    result = successful(api, runtime)
    with api["engine"].connect() as conn:
        row = conn.execute(text("SELECT * FROM backup_runs")).mappings().one()
    path = runtime.store.root / row["storage_key"]
    assert crypto.digest(path) == (result["checksum_sha256"], result["size_bytes"])


def test_restore_distinct_approval_permission_reason_and_stale_version(api, runtime):
    source = successful(api, runtime)
    req = restore_request(api, source)
    path = f"/api/v1/restores/{req['id']}/decision"
    data = {"version": 1, "decision": "APPROVE", "reason": "Synthetic approval reason"}
    assert api["client"].post(path, headers=auth(api, "Super Admin"), json=data).status_code == 403
    assert api["client"].post(path, headers=auth(api, "YRC Admin"), json=data).status_code == 403
    _, headers = second_admin(api)
    assert (
        api["client"].post(path, headers=headers, json={**data, "reason": " " * 10}).status_code
        == 422
    )
    assert api["client"].post(path, headers=headers, json=data).status_code == 200
    assert api["client"].post(path, headers=headers, json=data).status_code == 409
    assert api["client"].get("/api/v1/restores", headers=auth(api, "YRC Admin")).status_code == 403
    assert scalar(api, "SELECT COUNT(*) FROM restore_activity") == 2


def test_restore_revoked_approver_blocks_execution(api, runtime):
    _, req, _ = approved(api, runtime)
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE users SET is_active=FALSE WHERE id=:id"),
            {"id": req["approved_by_user_id"]},
        )
    assert not worker.process_restore(api["engine"], runtime)
    assert scalar(api, "SELECT status FROM restore_logs") == "BLOCKED"
    assert scalar(api, "SELECT safe_error_code FROM restore_logs") == "AUTHORITY_REVOKED"


def test_backup_history_and_restore_history_append_only(api, runtime):
    source = successful(api, runtime)
    restore_request(api, source)
    for table in ("backup_activity", "restore_activity"):
        for sql in (
            f"UPDATE {table} SET event_type=event_type",
            f"DELETE FROM {table}",
            f"TRUNCATE {table}",
        ):
            with pytest.raises(DBAPIError), api["engine"].begin() as conn:
                conn.execute(text(sql))
    for table in ("backup_runs", "restore_logs"):
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(f"DELETE FROM {table}"))


def test_backup_request_audit_failure_rolls_back_everything(api):
    with api["engine"].begin() as conn:
        conn.execute(
            text("""CREATE FUNCTION fail_backup_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN IF NEW.action='backups.requested' THEN RAISE EXCEPTION 'synthetic failure'; END IF;
        RETURN NEW; END $$""")
        )
        conn.execute(
            text(
                "CREATE TRIGGER fail_backup_audit BEFORE INSERT ON audit_logs "
                "FOR EACH ROW EXECUTE FUNCTION fail_backup_audit()"
            )
        )
    with pytest.raises(DBAPIError):
        queued(api)
    assert scalar(api, "SELECT COUNT(*) FROM backup_runs") == 0
    assert scalar(api, "SELECT COUNT(*) FROM backup_activity") == 0


def test_backup_schedule_and_retention_preserve_active_restore_source(api, runtime):
    runtime.settings = runtime.settings.model_copy(
        update={"backup_schedule_hours": 24, "backup_retention_days": 1}
    )
    assert jobs.schedule(api["engine"], runtime.settings)
    assert not jobs.schedule(api["engine"], runtime.settings)
    assert worker.process_backup(api["engine"], runtime)
    source = (
        api["client"].get("/api/v1/backups", headers=auth(api, "Super Admin")).json()["items"][0]
    )
    req = restore_request(api, source)
    assert req["status"] == "REQUESTED"
    future = datetime.now(UTC) + timedelta(days=3)
    assert not worker.retention(api["engine"], runtime, future)
    _, headers = second_admin(api)
    response = api["client"].post(
        f"/api/v1/restores/{req['id']}/decision",
        headers=headers,
        json={
            "version": 1,
            "decision": "REJECT",
            "reason": "Synthetic cancelled recovery exercise",
        },
    )
    assert response.status_code == 200
    assert worker.retention(api["engine"], runtime, future)
    assert scalar(api, "SELECT status FROM backup_runs") == "RETIRED"
    assert list(runtime.store.root.iterdir()) == []
    assert scalar(api, "SELECT COUNT(*) FROM backup_activity WHERE event_type='RETIRED'") == 1


def test_upgrade_0012_preserves_unknown_legacy_backup_metadata(api):
    with previous_revision(api, "0012") as (engine, cfg):
        with engine.begin() as conn:
            ident = conn.execute(
                text(
                    "INSERT INTO backup_runs(backup_type,status,storage_key) "
                    "VALUES ('MANUAL','SUCCEEDED','legacy-private') RETURNING id"
                )
            ).scalar_one()
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            row = (
                conn.execute(text("SELECT * FROM backup_runs WHERE id=:id"), {"id": ident})
                .mappings()
                .one()
            )
            assert row["is_legacy"] and row["verified_at"] is None
            assert row["encryption_algorithm"] is None and row["queued_at"] is None
            assert row["storage_key"] == "legacy-private"


def test_recovery_openapi_contracts(api):
    schema = api["client"].get("/api/openapi.json").json()
    assert schema["paths"]["/api/v1/backups"]["post"]["responses"]["202"]
    assert schema["paths"]["/api/v1/restores/{restore_id}/decision"]["post"]["requestBody"]
    assert schema["paths"]["/api/v1/reports/overview"]["get"]["responses"]["200"]
    assert schema["paths"]["/api/v1/reports/export"]["get"]["responses"]["200"]["content"][
        "text/csv"
    ]
    assert schema["components"]["schemas"]["BackupRequest"]["additionalProperties"] is False


def test_backup_retry_backoff_is_durable_and_eventually_fails(api, runtime):
    queued(api)
    settings = runtime.settings.model_copy(update={"backup_max_attempts": 2})
    first = jobs.claim_backup(api["engine"], uuid4(), settings)
    jobs.fail_backup(api["engine"], first, "PG_TOOL_FAILED")
    assert scalar(api, "SELECT status FROM backup_runs") == "QUEUED"
    assert scalar(api, "SELECT next_attempt_at>NOW() FROM backup_runs")
    assert jobs.claim_backup(api["engine"], uuid4(), settings) is None
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE backup_runs SET next_attempt_at=NOW()-INTERVAL '1 second'"))
    second = jobs.claim_backup(api["engine"], uuid4(), settings)
    jobs.fail_backup(api["engine"], second, "PG_TOOL_FAILED")
    assert scalar(api, "SELECT status FROM backup_runs") == "FAILED"
    assert scalar(api, "SELECT attempt_count FROM backup_runs") == 2
    assert scalar(api, "SELECT COUNT(*) FROM backup_activity WHERE event_type='RETRY'") == 1


def test_restore_database_guards_self_approval_missing_prebackup_and_no_fake_success(api, runtime):
    source = successful(api, runtime)
    req = restore_request(api, source)
    for sql in (
        "UPDATE restore_logs SET status='APPROVED',approved_by_user_id=initiated_by_user_id,"
        "approved_at=NOW(),approval_reason='Synthetic self approval'",
        "UPDATE restore_logs SET status='RUNNING',lease_owner=gen_random_uuid(),"
        "lease_token=gen_random_uuid(),lease_expires_at=NOW()+INTERVAL '1 minute'",
        "UPDATE restore_logs SET status='STAGED',validated_revision='0013',"
        "staging_verified_at=NOW()",
    ):
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(sql))
    assert scalar(api, "SELECT status FROM restore_logs") == "REQUESTED"
    assert scalar(api, "SELECT COUNT(*) FROM restore_activity") == 1
    assert scalar(api, "SELECT id FROM restore_logs") == UUID(req["id"])


def test_restore_expired_running_lease_blocks_without_repeating_external_restore(api, runtime):
    _, req, _ = approved(api, runtime)
    assert not worker.process_restore(api["engine"], runtime)
    assert worker.process_backup(api["engine"], runtime)
    job = jobs.claim_restore(api["engine"], uuid4(), runtime.settings)
    assert job is not None
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE restore_logs SET lease_expires_at=NOW()-INTERVAL '1 second'"))
    assert jobs.claim_restore(api["engine"], uuid4(), runtime.settings) is None
    assert scalar(api, "SELECT status FROM restore_logs") == "BLOCKED"
    assert scalar(api, "SELECT safe_error_code FROM restore_logs") == "STAGING_OUTCOME_UNKNOWN"
    assert not worker.process_restore(api["engine"], runtime)
    assert scalar(api, "SELECT COUNT(*) FROM restore_activity WHERE new_status='RUNNING'") == 1
    assert req["id"]


def test_restore_tampered_encrypted_archive_fails_without_loading_staging(api, runtime):
    source, _, _ = approved(api, runtime)
    assert not worker.process_restore(api["engine"], runtime)
    assert worker.process_backup(api["engine"], runtime)
    with api["engine"].connect() as conn:
        key = conn.execute(
            text("SELECT storage_key FROM backup_runs WHERE id=:id"), {"id": source["id"]}
        ).scalar_one()
    path = runtime.store.root / key
    content = bytearray(path.read_bytes())
    content[-1] ^= 1
    path.write_bytes(content)
    assert worker.process_restore(api["engine"], runtime)
    assert scalar(api, "SELECT status FROM restore_logs") == "BLOCKED"
    assert scalar(api, "SELECT safe_error_code FROM restore_logs") == "INTEGRITY_FAILED"
    target = create_engine(runtime.restorer.target_url)
    try:
        with target.connect() as conn:
            assert not conn.execute(
                text("SELECT 1 FROM pg_namespace WHERE nspname=:s"), {"s": runtime.restorer.schema}
            ).scalar_one_or_none()
    finally:
        target.dispose()


def test_retention_commits_non_restorable_state_before_deleting(api, runtime, monkeypatch):
    successful(api, runtime)
    runtime.settings = runtime.settings.model_copy(update={"backup_retention_days": 1})
    original = runtime.store.delete
    seen = []

    def inspect_committed(key):
        seen.append(scalar(api, "SELECT status FROM backup_runs"))
        original(key)

    monkeypatch.setattr(runtime.store, "delete", inspect_committed)
    assert worker.retention(api["engine"], runtime, datetime.now(UTC) + timedelta(days=3))
    assert seen == ["RETIRING"]
    assert scalar(api, "SELECT status FROM backup_runs") == "RETIRED"


def test_only_one_restore_worker_holds_fixed_target_lock(api):
    with jobs.staging_lock(api["engine"]) as first:
        assert first
        with jobs.staging_lock(api["engine"]) as second:
            assert not second
    with jobs.staging_lock(api["engine"]) as third:
        assert third


def test_concurrent_restore_decisions_commit_only_one_history_transition(api, runtime):
    source = successful(api, runtime)
    req = restore_request(api, source)
    _, headers = second_admin(api)

    def decide(_):
        return (
            api["client"]
            .post(
                f"/api/v1/restores/{req['id']}/decision",
                headers=headers,
                json={
                    "version": 1,
                    "decision": "APPROVE",
                    "reason": "Synthetic concurrent approval",
                },
            )
            .status_code
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(decide, range(2))) == [200, 409]
    assert scalar(api, "SELECT COUNT(*) FROM restore_activity WHERE event_type='APPROVED'") == 1


def test_restore_decision_audit_failure_rolls_back_approval(api, runtime):
    source = successful(api, runtime)
    req = restore_request(api, source)
    _, headers = second_admin(api)
    with api["engine"].begin() as conn:
        conn.execute(
            text("""CREATE FUNCTION fail_restore_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN IF NEW.action='restores.approved' THEN RAISE EXCEPTION 'synthetic failure'; END IF;
        RETURN NEW; END $$""")
        )
        conn.execute(
            text(
                "CREATE TRIGGER fail_restore_audit BEFORE INSERT ON audit_logs "
                "FOR EACH ROW EXECUTE FUNCTION fail_restore_audit()"
            )
        )
    with pytest.raises(DBAPIError):
        api["client"].post(
            f"/api/v1/restores/{req['id']}/decision",
            headers=headers,
            json={
                "version": 1,
                "decision": "APPROVE",
                "reason": "Synthetic approved restore request",
            },
        )
    assert scalar(api, "SELECT status FROM restore_logs") == "REQUESTED"
    assert scalar(api, "SELECT approved_by_user_id FROM restore_logs") is None
    assert scalar(api, "SELECT COUNT(*) FROM restore_activity") == 1


@pytest.mark.parametrize("fault", ["upload", "download", "corrupted_roundtrip"])
def test_backup_storage_failure_never_reports_verified_success(api, runtime, monkeypatch, fault):
    def failing(*args):
        raise OSError("synthetic private storage failure")

    if fault == "upload":
        monkeypatch.setattr(runtime.store, "put_file", failing)
    elif fault == "download":
        monkeypatch.setattr(runtime.store, "get_file", failing)
    else:
        original = runtime.store.get_file

        def corrupt(key, target, maximum):
            original(key, target, maximum)
            target.write_bytes(b"synthetic corruption")

        monkeypatch.setattr(runtime.store, "get_file", corrupt)
    queued(api)
    assert worker.process_backup(api["engine"], runtime)
    assert scalar(api, "SELECT status FROM backup_runs") == "FAILED"
    assert scalar(api, "SELECT verified_at FROM backup_runs") is None
    if fault != "upload":
        assert len(list(runtime.store.root.iterdir())) == 1  # Private uncertain orphan retained.


def test_sql_cannot_attribute_manual_backup_to_unauthorized_volunteer(api):
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(
            text(
                "INSERT INTO backup_runs(backup_type,status,request_key,triggered_by_user_id) "
                "VALUES ('MANUAL','QUEUED',:key,:actor)"
            ),
            {"key": uuid4(), "actor": api["accounts"]["Volunteer"]["id"]},
        )
    assert scalar(api, "SELECT COUNT(*) FROM backup_runs") == 0
