import io
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest

pytestmark = pytest.mark.integration


def auth(api, role="Volunteer", email=None):
    response = api["client"].post("/api/v1/auth/login", json={
        "email": email or api["accounts"][role]["email"], "password": "test-only-passphrase",
    })
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def make_request(api, domain_id=None):
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo

    token = auth(api, "YRC Admin")
    picture, metadata = io.BytesIO(), PngInfo()
    metadata.add_text("synthetic", str(uuid4()))
    Image.new("RGB", (8, 8), "white").save(picture, format="PNG", pnginfo=metadata)
    uploaded = api["client"].post("/api/v1/files/requisitions?filename=slip.png",
                                  headers={**token, "Content-Type": "image/png"},
                                  content=picture.getvalue())
    assert uploaded.status_code == 201, uploaded.text
    asset = uploaded.json()
    response = api["client"].post("/api/v1/requests", headers=token, json={
        "requisition_file_id": asset["id"], "ocr_extraction_id": asset["ocr_extraction_id"],
        "domain_id": domain_id or api["domain_id"], "patient_name": "SENSITIVE SYNTHETIC PATIENT",
        "required_blood_group": "B+", "component_type": "RDP", "units_required": "2",
        "hospital_name": "Synthetic Hospital", "attendant_phone": "+919876543210",
    })
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def coordination(api):
    return api, make_request(api)


def tag(api, request, token=None, target=None, tag_version=0):
    target_id = str(target or api["accounts"]["Volunteer"]["id"])
    return api["client"].post(f'/api/v1/requests/{request["id"]}/tags',
                              headers=token or auth(api, "Domain Lead"),
                              json={"volunteer_user_id": target_id,
                                    "expected_tag_version": tag_version})


def own_update(api, request, row, status, token=None):
    return api["client"].patch(f'/api/v1/requests/{request["id"]}/participation',
                               headers=token or auth(api),
                               json={"status": status, "version": row["version"]})


def count(api, table):
    from sqlalchemy import text
    # Fixed test-only allowlist, never a production SQL identifier from user input.
    assert table in {"request_volunteers", "request_activity", "notifications"}
    with api["engine"].connect() as conn:
        return conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()


@pytest.mark.parametrize("role", ["Domain Lead", "Coordinator", "YRC Admin", "Super Admin"])
def test_configured_managers_tag_once_with_atomic_notification(coordination, role):
    api, request = coordination
    response = tag(api, request, auth(api, role))
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["tag_active"] and row["participation_status"] == "NOTIFIED"
    assert row["tagged_by_user_id"] == str(api["accounts"][role]["id"])
    assert count(api, "request_volunteers") == 1
    assert count(api, "request_activity") == 1
    assert count(api, "notifications") == 1
    duplicate = tag(api, request, auth(api, role))
    assert duplicate.status_code == 409
    assert count(api, "notifications") == 1 and count(api, "request_activity") == 1
    inbox = api["client"].get("/api/v1/notifications", headers=auth(api)).json()["items"]
    assert len(inbox) == 1 and inbox[0]["reference_id"] == request["id"]
    assert inbox[0]["push_status"] == "NOT_REQUIRED"
    assert "SENSITIVE SYNTHETIC" not in str(inbox) and "+919876543210" not in str(inbox)


def test_domain_lead_cannot_manage_other_domain_but_coordinator_can(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        domain = conn.execute(text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")) \
            .scalar_one()
        conn.execute(text("INSERT INTO user_domains(user_id,domain_id) VALUES (:user,:domain)"),
                     {"user": api["accounts"]["Volunteer"]["id"], "domain": domain})
    request = make_request(api, str(domain))
    lead = auth(api, "Domain Lead")
    assert tag(api, request, lead).status_code == 404
    base = f'/api/v1/requests/{request["id"]}'
    assert api["client"].get(base + "/participants", headers=lead).status_code == 404
    assert api["client"].get(base + "/activity", headers=lead).status_code == 404
    assert tag(api, request, auth(api, "Coordinator")).status_code == 201


@pytest.mark.parametrize("invalid", ["inactive", "non_volunteer", "unrelated", "missing"])
def test_invalid_tag_target_creates_nothing(coordination, invalid):
    from sqlalchemy import text
    api, request = coordination
    target = api["accounts"]["Volunteer"]["id"]
    with api["engine"].begin() as conn:
        if invalid == "inactive":
            conn.execute(text("UPDATE users SET is_active=FALSE WHERE id=:id"), {"id": target})
        elif invalid == "unrelated":
            conn.execute(text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:id"),
                         {"id": target})
        elif invalid == "non_volunteer":
            target = api["accounts"]["Coordinator"]["id"]
        else:
            target = uuid4()
    assert tag(api, request, target=target).status_code == 422
    assert count(api, "request_volunteers") == count(api, "notifications") == 0


@pytest.mark.parametrize("permission", ["request.view", "request.manage", "request.tag_volunteers"])
def test_missing_manager_grant_is_respected(coordination, permission):
    from sqlalchemy import text
    api, request = coordination
    token = auth(api, "Domain Lead")
    with api["engine"].begin() as conn:
        conn.execute(text("""
            DELETE FROM role_permissions WHERE permission_key=:permission
                AND role_id=(SELECT id FROM roles WHERE name='Domain Lead')
        """), {"permission": permission})
    assert tag(api, request, token).status_code == 403
    assert count(api, "notifications") == 0


def test_volunteer_cannot_tag_and_clients_cannot_forge_identity(coordination):
    api, request = coordination
    token, manager = auth(api), auth(api, "Domain Lead")
    assert tag(api, request, token).status_code == 403
    base = f'/api/v1/requests/{request["id"]}'
    assert api["client"].post(base + "/tags", headers=manager, json={
        "volunteer_user_id": str(api["accounts"]["Volunteer"]["id"]),
        "tagged_by_user_id": str(api["accounts"]["Super Admin"]["id"]),
    }).status_code == 422
    assert api["client"].post(base + "/participation", headers=token,
                              json={"volunteer_user_id": str(uuid4())}).status_code == 422
    assert api["client"].post(base + "/participation", json={}).status_code == 401
    assert count(api, "request_volunteers") == 0


@pytest.mark.parametrize("status", ["FULFILLED", "CANCELLED", "EXPIRED"])
def test_terminal_requests_reject_coordination(coordination, status):
    from sqlalchemy import text
    api, request = coordination
    with api["engine"].begin() as conn:
        conn.execute(text("""
            UPDATE blood_requests SET status=:status,cancellation_reason=CASE
                WHEN :is_cancelled THEN 'Synthetic cancellation' ELSE NULL END WHERE id=:id
        """), {"status": status, "is_cancelled": status == "CANCELLED", "id": request["id"]})
    assert tag(api, request).status_code == 409
    assert api["client"].post(f'/api/v1/requests/{request["id"]}/participation',
                              headers=auth(api), json={}).status_code == 409
    assert count(api, "notifications") == 0


def test_tag_removal_keeps_work_and_retag_preserves_attribution(coordination):
    api, request = coordination
    manager, volunteer = auth(api, "Domain Lead"), auth(api)
    row = tag(api, request, manager).json()
    row = own_update(api, request, row, "ACKNOWLEDGED", volunteer).json()
    row = own_update(api, request, row, "WORKING", volunteer).json()
    base = f'/api/v1/requests/{request["id"]}'
    remove = base + f'/tags/{row["volunteer_user_id"]}?tag_version=1'
    assert api["client"].delete(remove, headers=manager).status_code == 204
    assert api["client"].delete(remove, headers=manager).status_code == 409
    assert tag(api, request, manager).status_code == 409  # Replay of initial tag cannot reassign.
    own = api["client"].get(base + "/participation", headers=volunteer).json()
    assert own["participation_status"] == "WORKING" and not own["tag_active"]
    assert api["client"].get(base, headers=volunteer).json()["sensitive_access"]
    assigned = api["client"].get(base + "/participants?active_tags_only=true", headers=manager)
    assert assigned.json()["items"] == []
    new = tag(api, request, auth(api, "Coordinator"), tag_version=1).json()
    assert new["id"] == row["id"] and new["tag_version"] == 2
    assert new["tagged_by_user_id"] == row["tagged_by_user_id"]
    assert new["current_tagged_by_user_id"] == str(api["accounts"]["Coordinator"]["id"])
    assert new["participation_status"] == "WORKING"
    assert api["client"].delete(remove, headers=manager).status_code == 409
    assert count(api, "request_volunteers") == 1 and count(api, "notifications") == 3


def test_independent_join_withdraw_rejoin_is_request_specific(coordination):
    api, request = coordination
    other = make_request(api)
    token = auth(api)
    base = f'/api/v1/requests/{request["id"]}'
    before = api["client"].get("/api/v1/auth/me", headers=token).json()["permissions"]
    assert not api["client"].get(base, headers=token).json()["sensitive_access"]
    joined = api["client"].post(base + "/participation", headers=token, json={})
    assert joined.status_code == 201, joined.text
    row = joined.json()
    assert row["participation_source"] == "SELF_JOINED" and not row["tag_active"]
    assert api["client"].post(base + "/participation", headers=token, json={}).status_code == 409
    assert api["client"].get(base, headers=token).json()["sensitive_access"]
    first_document = f'/api/v1/files/{request["requisition_file_id"]}/content'
    other_document = f'/api/v1/files/{other["requisition_file_id"]}/content'
    assert api["client"].get(first_document, headers=token).status_code == 200
    assert api["client"].get(other_document, headers=token).status_code == 404
    assert not api["client"].get(f'/api/v1/requests/{other["id"]}', headers=token) \
        .json()["sensitive_access"]
    assert api["client"].get("/api/v1/auth/me", headers=token).json()["permissions"] == before
    withdrawn = own_update(api, request, row, "WITHDRAWN", token)
    assert withdrawn.status_code == 200
    assert not api["client"].get(base, headers=token).json()["sensitive_access"]
    assert api["client"].get(first_document, headers=token).status_code == 404
    assert api["client"].get(base + "/activity", headers=token).status_code == 404
    rejoined = api["client"].post(base + "/participation", headers=token, json={}).json()
    assert rejoined["id"] == row["id"] and rejoined["version"] > row["version"]
    assert count(api, "request_volunteers") == 1 and count(api, "request_activity") == 3
    assert count(api, "notifications") == 0


def test_self_joined_origin_survives_manager_tag(coordination):
    api, request = coordination
    token = auth(api)
    joined = api["client"].post(
        f'/api/v1/requests/{request["id"]}/participation', headers=token, json={}
    ).json()
    response = tag(api, request)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["id"] == joined["id"] and row["participation_source"] == "SELF_JOINED"
    assert row["tagged_by_user_id"] is None and row["tag_active"]


def test_acknowledge_decline_retag_and_no_fabricated_completion(coordination):
    api, request = coordination
    row = tag(api, request).json()
    token = auth(api)
    assert own_update(api, request, row, "DONOR_FOUND", token).status_code == 422
    assert own_update(api, request, row, "DONE", token).status_code == 422
    declined = own_update(api, request, row, "UNAVAILABLE", token)
    assert declined.status_code == 200
    assert not declined.json()["tag_active"]
    new = tag(api, request, tag_version=1).json()
    assert new["tag_version"] == 2 and new["participation_status"] == "NOTIFIED"
    acknowledged = own_update(api, request, new, "ACKNOWLEDGED", token)
    assert acknowledged.status_code == 200
    assert own_update(api, request, new, "ACKNOWLEDGED", token).status_code == 409
    working = own_update(api, request, acknowledged.json(), "WORKING", token)
    assert working.status_code == 200
    found = own_update(api, request, working.json(), "DONOR_FOUND", token)
    assert found.status_code == 200 and found.json()["participation_status"] == "DONOR_FOUND"
    from sqlalchemy import text
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM donations")).scalar_one() == 0


def test_revoked_participation_removes_scoped_sensitive_access(coordination):
    from sqlalchemy import text
    api, request = coordination
    token = auth(api)
    base = f'/api/v1/requests/{request["id"]}'
    assert api["client"].post(base + "/participation", headers=token, json={}).status_code == 201
    with api["engine"].begin() as conn:
        conn.execute(text("""
            DELETE FROM role_permissions WHERE permission_key='request.participate'
                AND role_id=(SELECT id FROM roles WHERE name='Volunteer')
        """))
    assert not api["client"].get(base, headers=token).json()["sensitive_access"]
    assert api["client"].get(base + "/participation", headers=token).status_code == 403


def test_concurrent_duplicate_tags_create_one_assignment_and_notification(coordination):
    from yrc.core.errors import ServiceError
    from yrc.modules.access.policy import Principal
    from yrc.modules.requests.coordination_service import tag as tag_service

    api, request = coordination
    token = auth(api, "Domain Lead")
    me = api["client"].get("/api/v1/auth/me", headers=token).json()
    actor = Principal(api["accounts"]["Domain Lead"]["id"], uuid4(), "Domain Lead",
                      frozenset(me["permissions"]), frozenset({UUID(api["domain_id"])}))
    barrier = Barrier(2)

    def attempt():
        barrier.wait(timeout=10)
        try:
            tag_service(api["engine"], actor, UUID(request["id"]),
                        api["accounts"]["Volunteer"]["id"])
            return 201
        except ServiceError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))
    assert sorted(results) == [201, 409]
    assert count(api, "request_volunteers") == count(api, "notifications") == 1


def test_inbox_read_state_pagination_and_recipient_privacy(coordination):
    api, request = coordination
    token, manager = auth(api), auth(api, "Domain Lead")
    row = tag(api, request, manager).json()
    url = f'/api/v1/requests/{request["id"]}/tags/{row["volunteer_user_id"]}?tag_version=1'
    assert api["client"].delete(url, headers=manager).status_code == 204
    client = api["client"]
    unread = client.get("/api/v1/notifications/unread-count", headers=token)
    assert unread.json() == {"unread_count": 2}
    first = client.get("/api/v1/notifications?limit=1", headers=token).json()["items"][0]
    second = client.get("/api/v1/notifications?limit=1&offset=1", headers=token).json()["items"][0]
    assert first["id"] != second["id"]
    assert client.get(f'/api/v1/notifications/{first["id"]}', headers=manager).status_code == 404
    assert client.patch(f'/api/v1/notifications/{first["id"]}/read', headers=manager) \
        .status_code == 404
    read = client.patch(f'/api/v1/notifications/{first["id"]}/read', headers=token)
    assert read.status_code == 200 and read.json()["read_at"] is not None
    repeated = client.patch(f'/api/v1/notifications/{first["id"]}/read', headers=token)
    assert repeated.json()["read_at"] == read.json()["read_at"]
    unread = client.get("/api/v1/notifications/unread-count", headers=token)
    assert unread.json() == {"unread_count": 1}
    assert len(client.get("/api/v1/notifications?unread_only=true", headers=token)
               .json()["items"]) == 1
    assert client.get("/api/v1/notifications", headers=manager).json()["items"] == []
    assert client.get("/api/v1/notifications").status_code == 401
    assert client.get("/api/v1/notifications?limit=101", headers=token).status_code == 422


@pytest.mark.parametrize("stage", ["request_activity", "notifications"])
def test_failure_rolls_back_assignment_event_notification_and_audit(coordination, stage):
    from sqlalchemy import text
    api, request = coordination
    assert stage in {"request_activity", "notifications"}
    with api["engine"].begin() as conn:
        conn.connection.driver_connection.execute(f"""
            CREATE FUNCTION reject_coordination() RETURNS TRIGGER LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'synthetic failure' USING ERRCODE='23514'; END; $$;
            CREATE TRIGGER reject_coordination BEFORE INSERT ON {stage}
            FOR EACH ROW EXECUTE FUNCTION reject_coordination();
        """, prepare=False)
    assert tag(api, request).status_code == 409
    assert count(api, "request_volunteers") == 0
    assert count(api, "request_activity") == 0
    assert count(api, "notifications") == 0
    with api["engine"].connect() as conn:
        assert conn.execute(text("""
            SELECT COUNT(*) FROM audit_logs WHERE action='request.tagged'
        """)).scalar_one() == 0


@pytest.mark.parametrize("operation", ["UPDATE", "DELETE", "TRUNCATE"])
def test_activity_is_append_only_in_postgresql(coordination, operation):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    api, request = coordination
    assert tag(api, request).status_code == 201
    statements = {"UPDATE": "UPDATE request_activity SET event_type='TAG_REMOVED'",
                  "DELETE": "DELETE FROM request_activity", "TRUNCATE": "TRUNCATE request_activity"}
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(text(statements[operation]))
    assert count(api, "request_activity") == 1


def test_feed_is_scoped_paginated_and_contains_no_sensitive_metadata(coordination):
    api, request = coordination
    token, manager = auth(api), auth(api, "Domain Lead")
    base = f'/api/v1/requests/{request["id"]}'
    assert api["client"].get(base + "/activity", headers=token).status_code == 404
    row = tag(api, request, manager).json()
    assert api["client"].get(base + "/activity", headers=token).status_code == 404
    assert own_update(api, request, row, "ACKNOWLEDGED", token).status_code == 200
    response = api["client"].get(base + "/activity?limit=1", headers=token)
    assert response.status_code == 200
    feed = response.json()
    assert feed["items"][0]["event_type"] == "ACKNOWLEDGED"
    older = api["client"].get(base + f'/activity?before_id={feed["next_before_id"]}', headers=token)
    assert older.json()["items"][0]["event_type"] == "TAGGED"
    for forbidden in ("SENSITIVE SYNTHETIC", "+919876543210", "password", "token", "raw_text"):
        assert forbidden not in response.text
    assert api["client"].get(base + "/participants", headers=token).status_code == 403


def test_other_volunteer_cannot_read_or_change_existing_participation(coordination):
    from yrc.cli import create_member
    api, request = coordination
    row = tag(api, request).json()
    with api["engine"].begin() as conn:
        create_member(conn, name="Synthetic second Volunteer", email="second@example.org",
                      phone="+910000000001", role="Volunteer", password="test-only-passphrase")
    token = auth(api, email="second@example.org")
    base = f'/api/v1/requests/{request["id"]}'
    assert api["client"].get(base + "/participation", headers=token).status_code == 404
    assert own_update(api, request, row, "ACKNOWLEDGED", token).status_code == 404
    assert api["client"].patch(base + "/participation", headers=token, json={
        "status": "ACKNOWLEDGED", "version": row["version"],
        "volunteer_user_id": row["volunteer_user_id"],
    }).status_code == 422


@pytest.mark.parametrize("invalid", ["non_volunteer", "unrelated", "terminal"])
def test_database_enforces_participant_activation_invariants(coordination, invalid):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    api, request = coordination
    user = api["accounts"]["Volunteer"]["id"]
    with api["engine"].begin() as conn:
        if invalid == "non_volunteer":
            user = api["accounts"]["Coordinator"]["id"]
        elif invalid == "unrelated":
            conn.execute(text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:id"),
                         {"id": user})
        else:
            conn.execute(text("UPDATE blood_requests SET status='FULFILLED' WHERE id=:id"),
                         {"id": request["id"]})
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("""
            INSERT INTO request_volunteers(request_id,volunteer_user_id,
                participation_source,participation_status)
            VALUES (:request,:user,'SELF_JOINED','WORKING')
        """), {"request": request["id"], "user": user})


def test_database_rejects_origin_changes_and_duplicate_notifications(coordination):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    api, request = coordination
    row = tag(api, request).json()
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("UPDATE request_volunteers SET tagged_by_user_id=:actor WHERE id=:id"),
                     {"id": row["id"], "actor": api["accounts"]["Coordinator"]["id"]})
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("""
            INSERT INTO notifications(recipient_user_id,notification_type,title,body,
                reference_type,reference_id,push_status,request_activity_id)
            SELECT recipient_user_id,notification_type,title,body,reference_type,reference_id,
                push_status,request_activity_id FROM notifications LIMIT 1
        """))
    assert count(api, "notifications") == 1


@pytest.mark.parametrize("status", ["OPEN", "IN_PROGRESS", "PARTIALLY_FULFILLED"])
def test_volunteer_can_join_each_eligible_status_without_prior_assignment(coordination, status):
    from sqlalchemy import text
    api, request = coordination
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE blood_requests SET status=:status WHERE id=:id"),
                     {"status": status, "id": request["id"]})
    response = api["client"].post(f'/api/v1/requests/{request["id"]}/participation',
                                  headers=auth(api), json={})
    assert response.status_code == 201 and response.json()["participation_status"] == "WORKING"


def test_upgrade_from_0003_preserves_origin_work_and_legacy_unknowns(api):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    from yrc.cli import create_member

    schema = "yrc_legacy_" + uuid4().hex
    with api["engine"].begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(api["engine"].url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        cfg = Config(str(Path(__file__).parents[2] / "alembic.ini"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0003")
            lead = create_member(
                conn, name="Synthetic Legacy Lead", email="lead@example.org",
                phone="+910000000000", role="Domain Lead", password="test-password",
            )
            volunteer = create_member(
                conn, name="Synthetic Legacy Volunteer", email="v@example.org",
                phone="+910000000001", role="Volunteer", password="test-password",
            )
            withdrawn = create_member(
                conn, name="Synthetic Withdrawn Volunteer", email="w@example.org",
                phone="+910000000002", role="Volunteer", password="test-password",
            )
            domain = conn.execute(text("SELECT id FROM domains LIMIT 1")).scalar_one()
            asset = conn.execute(text("""
                INSERT INTO file_assets(uploaded_by_user_id,asset_type,storage_key,
                    original_filename,mime_type,size_bytes,sha256,storage_backend,verified_at)
                VALUES (:user,'REQUISITION_SLIP',:key,'synthetic.png','image/png',1,
                    :checksum,'local',NOW()) RETURNING id
            """), {"user": lead, "key": uuid4().hex * 2, "checksum": "a" * 64}).scalar_one()
            request = conn.execute(text("""
                INSERT INTO blood_requests(created_by_user_id,requisition_file_id,domain_id,
                    patient_name,required_blood_group,component_type,units_required,hospital_name)
                VALUES (:user,:file,:domain,'Synthetic SQL fixture','B+','RDP',1,'Synthetic')
                RETURNING id
            """), {"user": lead, "file": asset, "domain": domain}).scalar_one()
            participant = conn.execute(text("""
                INSERT INTO request_volunteers(request_id,volunteer_user_id,participation_source,
                    participation_status,tagged_by_user_id)
                VALUES (:request,:user,'TAGGED','WORKING',:actor) RETURNING id
            """), {"request": request, "user": volunteer, "actor": lead}).scalar_one()
            conn.execute(text("""
                INSERT INTO request_volunteers(request_id,volunteer_user_id,participation_source,
                    participation_status,tagged_by_user_id)
                VALUES (:request,:user,'TAGGED','WITHDRAWN',:actor)
            """), {"request": request, "user": withdrawn, "actor": lead})
            original_times = conn.execute(text("""
                SELECT created_at,updated_at FROM request_volunteers WHERE id=:id
            """), {"id": participant}).one()
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            row = conn.execute(text("SELECT * FROM request_volunteers WHERE id=:id"),
                               {"id": participant}).mappings().one()
            assert row["participation_source"] == "TAGGED" and row["tagged_by_user_id"] == lead
            assert row["participation_status"] == "WORKING" and row["tag_active"]
            assert row["tag_version"] == 1 and row["version"] == 1
            assert row["tag_removed_at"] is None and row["tag_removed_by_user_id"] is None
            assert (row["created_at"], row["updated_at"]) == tuple(original_times)
            historical = conn.execute(text("""
                SELECT * FROM request_volunteers WHERE volunteer_user_id=:user
            """), {"user": withdrawn}).mappings().one()
            assert historical["participation_status"] == "WITHDRAWN"
            assert not historical["tag_active"]
            assert historical["tag_removed_by_user_id"] is None
            snapshot = conn.execute(text("""
                SELECT * FROM request_activity WHERE participant_id=:participant
            """), {"participant": participant}).mappings().one()
            assert snapshot["event_type"] == "LEGACY_SNAPSHOT" and snapshot["actor_user_id"] is None
            assert conn.execute(text("SELECT COUNT(*) FROM notifications")).scalar_one() == 0
    finally:
        engine.dispose()
        with api["engine"].begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def test_closed_request_retains_history_without_stale_participation_access(coordination):
    from sqlalchemy import text
    api, request = coordination
    token = auth(api)
    base = f'/api/v1/requests/{request["id"]}'
    assert api["client"].post(base + "/participation", headers=token, json={}).status_code == 201
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE blood_requests SET status='FULFILLED' WHERE id=:id"),
                     {"id": request["id"]})
    assert not api["client"].get(base, headers=token).json()["sensitive_access"]
    assert api["client"].get(base + "/activity", headers=token).status_code == 404
    manager = auth(api, "Domain Lead")
    assert api["client"].get(base + "/activity", headers=manager).status_code == 200
    assert count(api, "request_activity") == 1 and count(api, "request_volunteers") == 1
