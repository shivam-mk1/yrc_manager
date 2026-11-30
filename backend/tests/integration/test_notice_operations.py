import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from donation_support import auth, image_bytes, scalar
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration


def draft(api, **changes):
    response = api["client"].post(
        "/api/v1/notices",
        headers=auth(api, "Coordinator"),
        json={"title": "Synthetic notice", "body": "Synthetic announcement", **changes},
    )
    assert response.status_code == 201, response.text
    return response.json()


def published(api, **changes):
    notice = draft(api, **changes)
    response = api["client"].post(
        f"/api/v1/notices/{notice['id']}/publish",
        headers=auth(api, "Coordinator"),
        json={"version": notice["version"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_notice_draft_publish_access_and_notification_atomicity(api):
    n = draft(api, requires_ack=True)
    path = f"/api/v1/notices/{n['id']}"
    response = api["client"].get(path, headers=auth(api))
    assert response.status_code == 404
    n = api["client"].post(path + "/publish", headers=auth(api, "Coordinator"), json={"version": 1})
    assert n.status_code == 200, n.text
    assert scalar(api, "SELECT COUNT(*) FROM notice_recipients") == 5
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 5
    assert api["client"].get(path, headers=auth(api)).status_code == 200
    assert (
        api["client"]
        .post(path + "/publish", headers=auth(api, "Coordinator"), json={"version": 2})
        .status_code
        == 409
    )
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 5


def test_notice_targeted_selected_only_and_snapshot_stability(api):
    from yrc.cli import create_member

    target = api["accounts"]["Volunteer"]["id"]
    n = published(api, audience={"include_filter_members": False, "user_ids": [str(target)]})
    assert scalar(api, "SELECT COUNT(*) FROM notice_recipients") == 1
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:id"), {"id": target}
        )
        other = create_member(
            conn,
            name="New Member",
            email="new.notice@example.org",
            phone="+910000000001",
            role="Volunteer",
            password="test-password",
        )
    assert api["client"].get(f"/api/v1/notices/{n['id']}", headers=auth(api)).status_code == 200
    response = api["client"].post(
        "/api/v1/auth/login", json={"email": "new.notice@example.org", "password": "test-password"}
    )
    headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    response = api["client"].get(f"/api/v1/notices/{n['id']}", headers=headers)
    assert response.status_code == 404
    assert scalar(api, "SELECT COUNT(*) FROM notice_recipients") == 1
    assert other


def test_notice_role_and_domain_intersection_plus_selected_union(api):
    with api["engine"].connect() as conn:
        role = conn.execute(text("SELECT id FROM roles WHERE name='Volunteer'")).scalar_one()
    n = published(
        api,
        domain_id=api["domain_id"],
        audience={"role_ids": [role], "user_ids": [str(api["accounts"]["YRC Admin"]["id"])]},
    )
    assert scalar(api, "SELECT COUNT(*) FROM notice_recipients") == 2
    target = api["accounts"]["Domain Lead"]["id"]
    assert scalar(api, "SELECT COUNT(*) FROM notice_recipients WHERE user_id=:id", id=target) == 0
    assert n["state"] == "PUBLISHED"


def test_notice_manage_permission_scope_and_escalation_denied(api):
    body = {"title": "Notice", "body": "Safe announcement", "domain_id": api["domain_id"]}
    response = api["client"].post("/api/v1/notices", headers=auth(api, "Domain Lead"), json=body)
    assert response.status_code == 403
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "INSERT INTO role_permissions(role_id,permission_key) SELECT id,"
                "'notices.manage' FROM roles WHERE name='Domain Lead'"
            )
        )
        other = conn.execute(
            text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")
        ).scalar_one()
    headers = auth(api, "Domain Lead")
    assert api["client"].post("/api/v1/notices", headers=headers, json=body).status_code == 201
    assert (
        api["client"]
        .post(
            "/api/v1/notices",
            headers=headers,
            json={"title": "Global", "body": "Safe announcement"},
        )
        .status_code
        == 404
    )
    assert (
        api["client"]
        .post(
            "/api/v1/notices",
            headers=headers,
            json={**body, "audience": {"domain_ids": [str(other)]}},
        )
        .status_code
        == 404
    )
    assert (
        api["client"]
        .post("/api/v1/notices", headers=headers, json={**body, "audience": {"all_active": True}})
        .status_code
        == 422
    )


def test_notice_schedule_restart_concurrent_claims_and_cancel(api):
    from yrc.modules.notices.scheduler import tick

    n = draft(api)
    headers = auth(api, "Coordinator")
    at = datetime.now(UTC) + timedelta(seconds=0.5)
    path = f"/api/v1/notices/{n['id']}"
    r = api["client"].post(
        path + "/schedule", headers=headers, json={"version": 1, "publish_at": at.isoformat()}
    )
    assert r.status_code == 200, r.text
    assert tick(api["engine"]) == 0
    time.sleep(0.6)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: tick(api["engine"]), range(2))) == [0, 1]
    assert scalar(api, "SELECT state FROM notices") == "PUBLISHED"
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 5
    assert tick(api["engine"]) == 0
    second = draft(api)
    r = api["client"].post(
        f"/api/v1/notices/{second['id']}/schedule",
        headers=headers,
        json={"version": 1, "publish_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
    )
    assert r.status_code == 200
    r = api["client"].post(
        f"/api/v1/notices/{second['id']}/cancel-schedule", headers=headers, json={"version": 2}
    )
    assert r.status_code == 200 and r.json()["state"] == "DRAFT"
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 5


def test_notice_expiry_is_hidden_before_worker_runs(api):
    from yrc.modules.notices.scheduler import tick

    headers = auth(api, "Coordinator")
    n = draft(api, expires_at=(datetime.now(UTC) + timedelta(seconds=1.4)).isoformat())
    response = api["client"].post(
        f"/api/v1/notices/{n['id']}/publish", headers=headers, json={"version": 1}
    )
    assert response.status_code == 200, response.text
    time.sleep(1.5)
    response = api["client"].get(f"/api/v1/notices/{n['id']}", headers=auth(api))
    assert response.status_code == 404
    assert api["client"].get("/api/v1/notices", headers=auth(api)).json()["items"] == []
    assert tick(api["engine"]) == 1
    assert scalar(api, "SELECT state FROM notices") == "EXPIRED"


def test_acknowledgement_idempotency_counts_privacy_and_export(api):
    n = published(api, requires_ack=True)
    path = f"/api/v1/notices/{n['id']}"
    headers = auth(api)
    first = api["client"].post(path + "/acknowledge", headers=headers, json={})
    second = api["client"].post(path + "/acknowledge", headers=headers, json={})
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert scalar(api, "SELECT COUNT(*) FROM notice_acknowledgements") == 1
    response = api["client"].get(path + "/acknowledgements", headers=headers)
    assert response.status_code == 403
    report = api["client"].get(path + "/acknowledgements", headers=auth(api, "Coordinator")).json()
    assert report["recipient_count"] == 5 and report["acknowledged_count"] == 1
    assert report["outstanding_count"] == 4
    csv = api["client"].get(path + "/acknowledgements/export", headers=auth(api, "Coordinator"))
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    assert "email" not in csv.text and "phone" not in csv.text
    assert (
        api["client"]
        .post(path + "/acknowledge", headers=headers, json={"user_id": str(uuid4())})
        .status_code
        == 422
    )


def test_notice_pin_withdraw_archive_and_invalid_versions(api):
    n = published(api)
    headers = auth(api, "Coordinator")
    path = f"/api/v1/notices/{n['id']}"
    pin = api["client"].post(path + "/pin", headers=headers, json={"version": 2, "is_pinned": True})
    assert pin.status_code == 200 and pin.json()["is_pinned"]
    assert (
        api["client"]
        .post(
            path + "/state",
            headers=headers,
            json={"version": 2, "state": "WITHDRAWN", "reason": "Synthetic withdrawal"},
        )
        .status_code
        == 409
    )
    r = api["client"].post(
        path + "/state",
        headers=headers,
        json={"version": 3, "state": "WITHDRAWN", "reason": "Synthetic withdrawal"},
    )
    assert r.status_code == 200
    response = api["client"].get(path, headers=auth(api))
    assert response.status_code == 404
    assert (
        api["client"]
        .post(path + "/state", headers=headers, json={"version": 4, "state": "ARCHIVED"})
        .status_code
        == 200
    )


def test_publication_rollback_leaves_no_snapshot_or_delivery(api):
    from yrc.modules.access.policy import Principal
    from yrc.modules.notices.contracts import Version
    from yrc.modules.notices.service import publish

    n = draft(api)
    with api["engine"].begin() as conn:
        conn.execute(
            text("""CREATE FUNCTION fail_notice_notify() RETURNS trigger LANGUAGE plpgsql
         AS $$ BEGIN RAISE EXCEPTION 'Synthetic failure'; END $$""")
        )
        conn.execute(
            text(
                "CREATE TRIGGER fail_notice_notify BEFORE INSERT ON notification_outbox "
                "FOR EACH ROW EXECUTE FUNCTION fail_notice_notify()"
            )
        )
    actor = Principal(
        api["accounts"]["Coordinator"]["id"],
        uuid4(),
        "Coordinator",
        frozenset({"notices.manage"}),
        frozenset(),
    )
    with pytest.raises(DBAPIError):
        publish(api["engine"], actor, UUID(n["id"]), Version(version=1))
    assert scalar(api, "SELECT state FROM notices") == "DRAFT"
    assert scalar(api, "SELECT COUNT(*) FROM notice_recipients") == 0
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 0


def test_notice_attachment_is_private_verified_no_ocr_and_replacement_history(api):
    n = draft(api)
    headers = auth(api, "Coordinator")
    path = f"/api/v1/notices/{n['id']}"
    response = api["client"].post(
        path + "/attachment?filename=poster.png",
        headers={**headers, "Content-Type": "image/png"},
        content=image_bytes(),
    )
    assert response.status_code == 201, response.text
    asset = response.json()
    assert "storage_key" not in asset
    assert scalar(api, "SELECT COUNT(*) FROM ocr_extractions") == 0
    content = f"/api/v1/files/notice-attachments/{asset['id']}/content"
    assert api["client"].get(content, headers=headers).content == image_bytes()
    response = api["client"].get(content, headers=auth(api))
    assert response.status_code == 404
    newer = api["client"].post(
        path + "/attachment?filename=poster.png",
        headers={**headers, "Content-Type": "image/png"},
        content=image_bytes(dimensions=(9, 9)),
    )
    assert newer.status_code == 201
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 2
    assert (
        api["client"].post(path + "/publish", headers=headers, json={"version": 3}).status_code
        == 200
    )
    new_content = f"/api/v1/files/notice-attachments/{newer.json()['id']}/content"
    assert api["client"].get(new_content, headers=auth(api)).status_code == 200
    response = api["client"].get(content, headers=auth(api))
    assert response.status_code == 404


@pytest.mark.parametrize("kind", ["signature", "mime", "path", "extension"])
def test_notice_upload_rejects_unsafe_files(api, kind):
    n = draft(api)
    filename = "poster.png"
    mime = "image/png"
    data = image_bytes()
    if kind == "signature":
        data = b"not an image"
    elif kind == "mime":
        mime = "application/pdf"
    elif kind == "path":
        filename = "../poster.png"
    else:
        filename = "poster.exe"
    response = api["client"].post(
        f"/api/v1/notices/{n['id']}/attachment",
        params={"filename": filename},
        headers={**auth(api, "Coordinator"), "Content-Type": mime},
        content=data,
    )
    assert response.status_code in {415, 422}
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0


def test_notice_history_snapshots_and_acknowledgements_are_sql_immutable(api):
    n = published(api, requires_ack=True)
    api["client"].post(f"/api/v1/notices/{n['id']}/acknowledge", headers=auth(api), json={})
    for statement in [
        "DELETE FROM notice_history",
        "TRUNCATE notice_recipients",
        "UPDATE notice_recipients SET requires_ack_snapshot=FALSE",
        "DELETE FROM notice_acknowledgements",
        "UPDATE notices SET body='changed after publication'",
        "DELETE FROM notices",
    ]:
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(statement))
    schema = api["client"].get("/api/openapi.json").json()
    assert "/api/v1/notices/{notice_id}/acknowledge" in schema["paths"]


def test_notice_legacy_upgrade_imports_current_access_without_delivery_replay(api):
    from alembic import command
    from migration_support import previous_revision

    from yrc.cli import create_member

    with previous_revision(api, "0011") as (engine, cfg):
        with engine.begin() as conn:
            user = create_member(
                conn,
                name="Synthetic Member",
                email="m@example.org",
                phone="+910000000000",
                role="Volunteer",
                password="test-password",
            )
            notice = conn.execute(
                text(
                    "INSERT INTO notices(title,body,is_published,created_by_user_id) "
                    "VALUES ('Legacy','Safe old message',TRUE,:user) RETURNING id"
                ),
                {"user": user},
            ).scalar_one()
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0012")
            old = (
                conn.execute(text("SELECT * FROM notices WHERE id=:id"), {"id": notice})
                .mappings()
                .one()
            )
            assert old["published_at"] is None and old["state"] == "PUBLISHED"
            snapshot = conn.execute(text("SELECT * FROM notice_recipients")).mappings().one()
            assert (
                snapshot["user_id"] == user
                and snapshot["snapshot_origin"] == "LEGACY_CURRENT_ACCESS"
            )
            assert conn.execute(text("SELECT COUNT(*) FROM notification_outbox")).scalar_one() == 0
            assert conn.execute(text("SELECT COUNT(*) FROM notice_history")).scalar_one() == 0


def schedule_soon(api, notice, headers):
    at = datetime.now(UTC) + timedelta(seconds=0.5)
    response = api["client"].post(
        f"/api/v1/notices/{notice['id']}/schedule",
        headers=headers,
        json={"version": notice["version"], "publish_at": at.isoformat()},
    )
    assert response.status_code == 200, response.text
    time.sleep(0.6)
    return response.json()


def test_notice_retry_blocks_without_losing_work_and_can_be_rescheduled(api, monkeypatch):
    from yrc.core.config import get_settings
    from yrc.modules.notices.scheduler import tick

    with api["engine"].connect() as conn:
        role = conn.execute(text("SELECT id FROM roles WHERE name='Volunteer'")).scalar_one()
    monkeypatch.setattr(get_settings(), "notice_publish_max_attempts", 1)
    n = draft(api, audience={"role_ids": [role]})
    headers = auth(api, "Coordinator")
    schedule_soon(api, n, headers)
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE users SET is_active=FALSE WHERE id=:id"),
            {"id": api["accounts"]["Volunteer"]["id"]},
        )
    assert tick(api["engine"]) == 1
    assert scalar(api, "SELECT publish_blocked FROM notices")
    assert scalar(api, "SELECT last_publish_error FROM notices") == "NO_RECIPIENTS"
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 0
    n = api["client"].get(f"/api/v1/notices/{n['id']}", headers=headers).json()
    n = (
        api["client"]
        .post(
            f"/api/v1/notices/{n['id']}/cancel-schedule",
            headers=headers,
            json={"version": n["version"]},
        )
        .json()
    )
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE users SET is_active=TRUE WHERE id=:id"),
            {"id": api["accounts"]["Volunteer"]["id"]},
        )
    schedule_soon(api, n, headers)
    assert tick(api["engine"]) == 1
    assert scalar(api, "SELECT state FROM notices") == "PUBLISHED"
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 1


def test_scheduled_authority_revocation_blocks_publication(api):
    from yrc.modules.notices.scheduler import tick

    n = draft(api)
    headers = auth(api, "Coordinator")
    schedule_soon(api, n, headers)
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "DELETE FROM role_permissions WHERE permission_key='notices.manage' "
                "AND role_id=(SELECT id FROM roles WHERE name='Coordinator')"
            )
        )
    assert tick(api["engine"]) == 1
    assert scalar(api, "SELECT publish_blocked FROM notices")
    assert scalar(api, "SELECT last_publish_error FROM notices") == "AUTHORITY_REVOKED"
    assert scalar(api, "SELECT COUNT(*) FROM notice_recipients") == 0
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 0


def test_missed_schedule_expiry_never_fabricates_publication(api):
    from yrc.modules.notices.scheduler import tick

    headers = auth(api, "Coordinator")
    n = draft(api, expires_at=(datetime.now(UTC) + timedelta(seconds=1.5)).isoformat())
    at = datetime.now(UTC) + timedelta(seconds=0.5)
    response = api["client"].post(
        f"/api/v1/notices/{n['id']}/schedule",
        headers=headers,
        json={"version": 1, "publish_at": at.isoformat()},
    )
    assert response.status_code == 200, response.text
    time.sleep(1.6)
    assert tick(api["engine"]) == 1
    assert scalar(api, "SELECT state FROM notices") == "EXPIRED"
    assert scalar(api, "SELECT published_at FROM notices") is None
    assert scalar(api, "SELECT COUNT(*) FROM notice_recipients") == 0
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 0


@pytest.mark.parametrize("damage", ["missing", "hash"])
def test_notice_attachment_storage_integrity(api, damage):
    n = draft(api)
    headers = auth(api, "Coordinator")
    response = api["client"].post(
        f"/api/v1/notices/{n['id']}/attachment?filename=poster.png",
        headers={**headers, "Content-Type": "image/png"},
        content=image_bytes(),
    )
    assert response.status_code == 201
    asset = response.json()
    key = scalar(api, "SELECT storage_key FROM file_assets WHERE id=:id", id=asset["id"])
    if damage == "missing":
        api["storage"].delete(key)
    else:
        (api["storage"].root / key).write_bytes(b"corrupt private object")
    response = api["client"].get(
        f"/api/v1/files/notice-attachments/{asset['id']}/content", headers=headers
    )
    assert response.status_code == 503


def test_notice_upload_failure_and_size_limit_leave_no_database_asset(api, monkeypatch):
    from yrc.core.config import get_settings

    n = draft(api)
    headers = auth(api, "Coordinator")
    path = f"/api/v1/notices/{n['id']}/attachment?filename=poster.png"
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 1024)
    response = api["client"].post(
        path, headers={**headers, "Content-Type": "image/png"}, content=b"x" * 1025
    )
    assert response.status_code == 413
    actual_put = api["storage"].put

    def fail(key, data, mime):
        actual_put(key, data, mime)
        raise OSError("Synthetic storage failure")

    monkeypatch.setattr(api["storage"], "put", fail)
    response = api["client"].post(
        path, headers={**headers, "Content-Type": "image/png"}, content=image_bytes()
    )
    assert response.status_code == 503
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
    assert list(api["storage"].root.iterdir()) == []
    response = api["client"].post(
        path, headers={**auth(api), "Content-Type": "image/png"}, content=image_bytes()
    )
    assert response.status_code == 403


def test_notice_database_attachment_failure_retains_private_object(api):
    from yrc.modules.access.policy import Principal
    from yrc.modules.notices.files import attach

    n = draft(api)
    with api["engine"].begin() as conn:
        conn.execute(
            text("""CREATE FUNCTION fail_attachment_audit() RETURNS trigger LANGUAGE plpgsql
          AS $$ BEGIN IF NEW.action='notices.attachment_changed' THEN
          RAISE EXCEPTION 'Synthetic failure'; END IF; RETURN NEW; END $$""")
        )
        conn.execute(
            text(
                "CREATE TRIGGER fail_attachment_audit BEFORE INSERT ON audit_logs "
                "FOR EACH ROW EXECUTE FUNCTION fail_attachment_audit()"
            )
        )
    actor = Principal(
        api["accounts"]["Coordinator"]["id"],
        uuid4(),
        "Coordinator",
        frozenset({"notices.manage"}),
        frozenset(),
    )
    with pytest.raises(DBAPIError):
        attach(
            api["engine"],
            api["storage"],
            actor,
            UUID(n["id"]),
            image_bytes(),
            "poster.png",
            "image/png",
            10 * 1024 * 1024,
        )
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
    assert scalar(api, "SELECT attachment_file_id FROM notices") is None
    assert len(list(api["storage"].root.iterdir())) == 1


def test_concurrent_acknowledgement_is_one_record(api):
    from yrc.modules.access.policy import Principal
    from yrc.modules.notices.service import acknowledge

    n = published(api, requires_ack=True)
    actor = Principal(
        api["accounts"]["Volunteer"]["id"],
        uuid4(),
        "Volunteer",
        frozenset({"notices.acknowledge", "notices.view"}),
        frozenset(),
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda _: acknowledge(api["engine"], actor, UUID(n["id"])), range(2)))
    assert rows[0] == rows[1]
    assert scalar(api, "SELECT COUNT(*) FROM notice_acknowledgements") == 1


@pytest.mark.parametrize("violation", ["snapshot", "obligation", "wrong_type", "scheduled_early"])
def test_notice_sql_guards(api, violation):
    n = draft(api, requires_ack=True)
    if violation == "snapshot":
        statement = (
            "UPDATE notices SET state='PUBLISHED',is_published=TRUE,published_at=NOW() WHERE id=:id"
        )
        params = {"id": n["id"]}
    elif violation == "obligation":
        statement = """INSERT INTO notice_recipients(notice_id,user_id,
          role_snapshot,requires_ack_snapshot) VALUES (:id,:user,'Volunteer',FALSE)"""
        params = {"id": n["id"], "user": api["accounts"]["Volunteer"]["id"]}
    elif violation == "scheduled_early":
        r = api["client"].post(
            f"/api/v1/notices/{n['id']}/schedule",
            headers=auth(api, "Coordinator"),
            json={"version": 1, "publish_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
        )
        assert r.status_code == 200
        statement = (
            "UPDATE notices SET state='PUBLISHED',is_published=TRUE,published_at=NOW() WHERE id=:id"
        )
        params = {"id": n["id"]}
    else:
        with api["engine"].begin() as conn:
            asset = conn.execute(
                text("""INSERT INTO file_assets(uploaded_by_user_id,asset_type,storage_key,
              original_filename,mime_type,size_bytes,sha256,storage_backend,verified_at)
              VALUES (:user,'DONATION_PHOTO',:key,'photo.png','image/png',1,:sha,'local',NOW())
              RETURNING id"""),
                {
                    "user": api["accounts"]["Coordinator"]["id"],
                    "key": uuid4().hex * 2,
                    "sha": "0" * 64,
                },
            ).scalar_one()
        statement = (
            "UPDATE notices SET attachment_file_id=:asset,"
            "attachment_uploaded_by_user_id=:user WHERE id=:id"
        )
        params = {"id": n["id"], "asset": asset, "user": api["accounts"]["Coordinator"]["id"]}
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(text(statement), params)


def test_notice_openapi_describes_private_binary_and_csv_contracts(api):
    paths = api["client"].get("/api/openapi.json").json()["paths"]
    post = paths["/api/v1/notices/{notice_id}/attachment"]["post"]
    assert set(post["requestBody"]["content"]) == {"application/pdf", "image/png", "image/jpeg"}
    assert (
        "text/csv"
        in paths["/api/v1/notices/{notice_id}/acknowledgements/export"]["get"]["responses"]["200"][
            "content"
        ]
    )
    download = paths["/api/v1/files/notice-attachments/{asset_id}/content"]["get"]
    assert download["responses"]["200"]["content"]["image/png"]["schema"]["format"] == "binary"


@pytest.mark.parametrize("permission", ["notices.view", "notices.acknowledge"])
def test_revoked_notice_self_service_permission_is_enforced(api, permission):
    n = published(api, requires_ack=True)
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "DELETE FROM role_permissions WHERE permission_key=:permission "
                "AND role_id=(SELECT id FROM roles WHERE name='Volunteer')"
            ),
            {"permission": permission},
        )
    path = f"/api/v1/notices/{n['id']}"
    headers = auth(api)
    response = (
        api["client"].get(path, headers=headers)
        if permission == "notices.view"
        else api["client"].post(path + "/acknowledge", headers=headers, json={})
    )
    assert response.status_code == 403


def test_legacy_notice_role_filters_and_unpublished_state_are_preserved(api):
    from alembic import command
    from migration_support import previous_revision

    from yrc.cli import create_member

    with previous_revision(api, "0011") as (engine, cfg):
        with engine.begin() as conn:
            member = create_member(
                conn,
                name="Synthetic Volunteer",
                email="v@example.org",
                phone="+910000000000",
                role="Volunteer",
                password="test-password",
            )
            coordinator = create_member(
                conn,
                name="Synthetic Coordinator",
                email="c@example.org",
                phone="+910000000001",
                role="Coordinator",
                password="test-password",
            )
            ids = []
            for title, public in [("Global", True), ("Role filter", True), ("Unpublished", False)]:
                ids.append(
                    conn.execute(
                        text(
                            "INSERT INTO notices(title,body,is_published,created_by_user_id) "
                            "VALUES (:title,'Safe legacy message',:public,:actor) RETURNING id"
                        ),
                        {"title": title, "public": public, "actor": coordinator},
                    ).scalar_one()
                )
            conn.execute(
                text(
                    "INSERT INTO notice_audience_roles(notice_id,role_id) SELECT :id,id "
                    "FROM roles WHERE name='Volunteer'"
                ),
                {"id": ids[1]},
            )
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0012")

            def recipients(nid):
                return set(
                    conn.execute(
                        text("SELECT user_id FROM notice_recipients WHERE notice_id=:id"),
                        {"id": nid},
                    ).scalars()
                )

            assert recipients(ids[0]) == {member, coordinator}
            assert recipients(ids[1]) == {member}
            assert recipients(ids[2]) == set()
            assert (
                conn.execute(
                    text("SELECT state FROM notices WHERE id=:id"), {"id": ids[2]}
                ).scalar_one()
                == "LEGACY"
            )
