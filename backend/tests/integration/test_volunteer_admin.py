from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from donation_support import auth, make_request, scalar
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration


def window(**changes):
    start = datetime.now(UTC) + timedelta(days=2)
    return {
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=2)).isoformat(),
        **changes,
    }


def membership_path(api):
    return f"/api/v1/volunteers/{api['accounts']['Volunteer']['id']}/memberships/{api['domain_id']}"


def test_scoped_directory_counts_search_pagination_and_privacy(api):
    url = "/api/v1/volunteers?domain_id=" + api["domain_id"]
    headers = auth(api, "Domain Lead")
    result = api["client"].get(url, headers=headers)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["active_count"] == 1 and body["inactive_count"] == 0
    assert len(body["items"]) == 1
    assert not {"email", "phone", "password_hash"} & body["items"][0].keys()
    assert api["client"].get(url + "&search=missing", headers=headers).json()["items"] == []
    assert api["client"].get(url + "&offset=1", headers=headers).json()["items"] == []
    assert api["client"].get(url, headers=auth(api)).status_code == 403
    assert api["client"].get(url).status_code == 401


def test_membership_deactivation_reactivation_preserves_history_and_work(api):
    request = make_request(api)
    volunteer = auth(api)
    join = api["client"].post(
        f"/api/v1/requests/{request['id']}/participation", headers=volunteer, json={}
    )
    assert join.status_code == 201, join.text
    headers = auth(api, "YRC Admin")
    path = membership_path(api)
    removed = api["client"].put(path, headers=headers, json={"is_active": False, "version": 1})
    assert removed.status_code == 200, removed.text
    assert not removed.json()["membership_active"]
    assert scalar(api, "SELECT COUNT(*) FROM request_volunteers") == 1
    assert scalar(api, "SELECT COUNT(*) FROM membership_history") == 1
    assert (
        api["client"]
        .get(f"/api/v1/requests/{request['id']}", headers=volunteer)
        .json()
        .get("attendant_phone")
        is None
    )
    restored = api["client"].put(path, headers=headers, json={"is_active": True, "version": 2})
    assert restored.status_code == 200
    assert scalar(api, "SELECT COUNT(*) FROM membership_history") == 2
    assert scalar(api, "SELECT COUNT(*) FROM request_activity") == 1


@pytest.mark.parametrize("role", ["Volunteer", "Domain Lead", "Coordinator"])
def test_membership_escalation_denied(api, role):
    response = api["client"].put(
        membership_path(api), headers=auth(api, role), json={"is_active": False, "version": 1}
    )
    assert response.status_code == 403
    assert scalar(api, "SELECT COUNT(*) FROM membership_history") == 0


def test_cross_domain_manager_privacy_and_new_membership(api):
    with api["engine"].begin() as conn:
        domain = conn.execute(
            text("INSERT INTO domains(name) VALUES ('Synthetic Other') RETURNING id")
        ).scalar_one()
    path = f"/api/v1/volunteers?domain_id={domain}"
    assert api["client"].get(path, headers=auth(api, "Domain Lead")).status_code == 404
    target = api["accounts"]["Volunteer"]["id"]
    response = api["client"].put(
        f"/api/v1/volunteers/{target}/memberships/{domain}",
        headers=auth(api, "YRC Admin"),
        json={"is_active": True, "version": 0},
    )
    assert response.status_code == 200, response.text
    assert api["client"].get(path, headers=auth(api, "Coordinator")).json()["active_count"] == 1


def test_inactive_membership_rejects_new_tag_at_service_and_sql(api):
    request = make_request(api)
    api["client"].put(
        membership_path(api),
        headers=auth(api, "YRC Admin"),
        json={"is_active": False, "version": 1},
    )
    target = api["accounts"]["Volunteer"]["id"]
    assert (
        api["client"]
        .post(
            f"/api/v1/requests/{request['id']}/tags",
            headers=auth(api, "Domain Lead"),
            json={"volunteer_user_id": str(target)},
        )
        .status_code
        == 422
    )
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(
            text("""INSERT INTO request_volunteers(request_id,volunteer_user_id,
          participation_source,participation_status) VALUES (:request,:user,'SELF_JOINED','WORKING')
        """),
            {"request": request["id"], "user": target},
        )
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 0


def test_availability_create_update_cancel_history_and_pagination(api):
    headers = auth(api)
    body = window()
    result = api["client"].post("/api/v1/me/availability", headers=headers, json=body)
    assert result.status_code == 201, result.text
    saved = result.json()
    url = "/api/v1/me/availability/" + saved["id"]
    changed = api["client"].patch(
        url, headers=headers, json={**body, "status": "UNAVAILABLE", "version": 1}
    )
    assert changed.status_code == 200
    assert changed.json()["version"] == 2
    assert (
        api["client"]
        .patch(url, headers=headers, json={**body, "status": "CANCELLED", "version": 1})
        .status_code
        == 409
    )
    assert (
        api["client"]
        .patch(url, headers=headers, json={**body, "status": "CANCELLED", "version": 2})
        .status_code
        == 200
    )
    assert (
        api["client"]
        .patch(url, headers=headers, json={**body, "status": "AVAILABLE", "version": 3})
        .status_code
        == 409
    )
    assert scalar(api, "SELECT COUNT(*) FROM availability_history") == 3
    assert len(api["client"].get("/api/v1/me/availability", headers=headers).json()["items"]) == 1
    assert (
        api["client"].get("/api/v1/me/availability?offset=1", headers=headers).json()["items"] == []
    )


def test_availability_ownership_spoof_and_past_rejection(api):
    from yrc.cli import create_member

    with api["engine"].begin() as conn:
        user = create_member(
            conn,
            name="Other Volunteer",
            email="other@example.org",
            phone="+910000000001",
            role="Volunteer",
            password="test-password",
        )
        old = conn.execute(
            text(
                "INSERT INTO volunteer_availability(user_id,starts_at,ends_at,"
                "status) VALUES (:user,NOW()+INTERVAL '3 days',"
                "NOW()+INTERVAL '4 days','AVAILABLE') RETURNING id"
            ),
            {"user": user},
        ).scalar_one()
    headers = auth(api)
    assert (
        api["client"]
        .patch(
            f"/api/v1/me/availability/{old}",
            headers=headers,
            json={**window(), "status": "CANCELLED", "version": 1},
        )
        .status_code
        == 404
    )
    assert (
        api["client"]
        .post("/api/v1/me/availability", headers=headers, json=window(user_id=str(user)))
        .status_code
        == 422
    )
    assert (
        api["client"]
        .post(
            "/api/v1/me/availability",
            headers=headers,
            json=window(starts_at=(datetime.now(UTC) - timedelta(days=1)).isoformat()),
        )
        .status_code
        == 422
    )


def test_concurrent_overlapping_availability_serializes(api):
    from yrc.core.errors import ServiceError
    from yrc.modules.access.policy import Principal
    from yrc.modules.volunteers.contracts import WindowCreate
    from yrc.modules.volunteers.service import save_window

    actor = Principal(
        api["accounts"]["Volunteer"]["id"],
        uuid4(),
        "Volunteer",
        frozenset({"volunteers.availability.own"}),
        frozenset(),
    )
    data = WindowCreate(**window())

    def create(_):
        try:
            save_window(api["engine"], actor, data)
            return 201
        except ServiceError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(create, range(2))) == [201, 409]
    assert scalar(api, "SELECT COUNT(*) FROM availability_history") == 1


def test_database_rejects_overlap_and_preserves_immutable_history(api):
    headers = auth(api)
    assert (
        api["client"].post("/api/v1/me/availability", headers=headers, json=window()).status_code
        == 201
    )
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(
            text("""INSERT INTO volunteer_availability(user_id,starts_at,ends_at,status)
         SELECT user_id,starts_at,ends_at,'UNAVAILABLE' FROM volunteer_availability""")
        )
    for sql in [
        "DELETE FROM user_domains",
        "DELETE FROM volunteer_availability",
        "UPDATE availability_history SET status='CANCELLED'",
        "TRUNCATE availability_history",
    ]:
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(sql))


def test_membership_rollback_and_stale_version(api):
    with api["engine"].begin() as conn:
        conn.execute(
            text("""CREATE FUNCTION reject_member_audit() RETURNS trigger LANGUAGE plpgsql
         AS $$ BEGIN IF NEW.action='volunteers.membership' THEN
         RAISE EXCEPTION 'Synthetic failure'; END IF; RETURN NEW; END $$""")
        )
        conn.execute(
            text(
                "CREATE TRIGGER reject_member_audit BEFORE INSERT ON audit_logs "
                "FOR EACH ROW EXECUTE FUNCTION reject_member_audit()"
            )
        )
    from yrc.modules.access.policy import Principal
    from yrc.modules.volunteers.contracts import MembershipUpdate
    from yrc.modules.volunteers.service import membership

    actor = Principal(
        api["accounts"]["YRC Admin"]["id"],
        uuid4(),
        "YRC Admin",
        frozenset({"volunteers.membership.manage", "volunteers.view", "users.manage"}),
        frozenset(),
    )
    with pytest.raises(DBAPIError):
        membership(
            api["engine"],
            actor,
            UUID(api["domain_id"]),
            api["accounts"]["Volunteer"]["id"],
            MembershipUpdate(is_active=False, version=1),
        )
    assert scalar(api, "SELECT COUNT(*) FROM membership_history") == 0
    assert scalar(api, "SELECT bool_and(is_active) FROM user_domains")


def test_own_assignments_and_manager_availability_privacy(api):
    headers = auth(api)
    api["client"].post("/api/v1/me/availability", headers=headers, json=window())
    target = api["accounts"]["Volunteer"]["id"]
    path = f"/api/v1/volunteers/{target}/availability?domain_id={api['domain_id']}"
    assert api["client"].get(path, headers=headers).status_code == 403
    assert len(api["client"].get(path, headers=auth(api, "Domain Lead")).json()["items"]) == 1
    assert api["client"].get("/api/v1/me/assignments", headers=headers).json()["items"] == []
    schema = api["client"].get("/api/openapi.json").json()
    assert "/api/v1/me/assignments" in schema["paths"]
    assert "user_id" not in schema["components"]["schemas"]["WindowCreate"]["properties"]


def test_upgrade_0007_preserves_unknown_membership_attribution(api):
    from alembic import command
    from migration_support import previous_revision

    from yrc.cli import create_member

    with previous_revision(api, "0007") as (engine, cfg):
        with engine.begin() as conn:
            user = create_member(
                conn,
                name="Synthetic Upgrade Volunteer",
                email="migration@example.org",
                phone="+910000000000",
                role="Volunteer",
                password="test-password",
            )
            before = dict(
                conn.execute(text("SELECT * FROM user_domains WHERE user_id=:user"), {"user": user})
                .mappings()
                .one()
            )
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0008")
            after = (
                conn.execute(text("SELECT * FROM user_domains WHERE user_id=:user"), {"user": user})
                .mappings()
                .one()
            )
            assert all(after[k] == v for k, v in before.items())
            assert after["is_active"] and after["changed_by_user_id"] is None
            assert after["activated_at"] is None
            assert conn.execute(text("SELECT COUNT(*) FROM membership_history")).scalar_one() == 0


def test_revoked_membership_permission_and_stale_version(api):
    headers = auth(api, "YRC Admin")
    path = membership_path(api)
    assert (
        api["client"]
        .put(path, headers=headers, json={"is_active": False, "version": 0})
        .status_code
        == 409
    )
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "DELETE FROM role_permissions WHERE permission_key="
                "'volunteers.membership.manage' AND role_id="
                "(SELECT id FROM roles WHERE name='YRC Admin')"
            )
        )
    assert (
        api["client"]
        .put(path, headers=headers, json={"is_active": False, "version": 1})
        .status_code
        == 403
    )


def test_assignments_only_show_authenticated_member(api):
    request = make_request(api)
    headers = auth(api)
    assert (
        api["client"]
        .post(f"/api/v1/requests/{request['id']}/participation", headers=headers, json={})
        .status_code
        == 201
    )
    own = api["client"].get("/api/v1/me/assignments", headers=headers).json()["items"]
    assert len(own) == 1 and own[0]["id"] == request["id"]
    assert "patient" not in str(own).lower()
    assert (
        api["client"]
        .get("/api/v1/me/assignments", headers=auth(api, "Coordinator"))
        .json()["items"]
        == []
    )


def test_membership_history_cannot_be_rewritten(api):
    assert (
        api["client"]
        .put(
            membership_path(api),
            headers=auth(api, "Super Admin"),
            json={"is_active": False, "version": 1},
        )
        .status_code
        == 200
    )
    for statement in [
        "DELETE FROM membership_history",
        "UPDATE membership_history SET is_active=TRUE",
        "TRUNCATE membership_history",
    ]:
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(statement))
