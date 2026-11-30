from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from donation_support import auth, create_donor, scalar
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration


def event_data(api, **changes):
    now = datetime.now(UTC)
    return {
        "domain_id": api["domain_id"],
        "title": "Synthetic Camp",
        "event_type": "BLOOD_CAMP",
        "starts_at": (now + timedelta(days=2)).isoformat(),
        "ends_at": (now + timedelta(days=2, hours=4)).isoformat(),
        "registration_opens_at": (now - timedelta(days=1)).isoformat(),
        "registration_closes_at": (now + timedelta(days=1)).isoformat(),
        "volunteer_target": 5,
        "donor_target": 5,
        **changes,
    }


def camp(api, **changes):
    r = api["client"].post(
        "/api/v1/events", headers=auth(api, "Domain Lead"), json=event_data(api, **changes)
    )
    assert r.status_code == 201, r.text
    return r.json()


def event_state(api, event, status, **changes):
    r = api["client"].post(
        f"/api/v1/events/{event['id']}/state",
        headers=auth(api, "Domain Lead"),
        json={"status": status, "version": event["version"], **changes},
    )
    assert r.status_code == 200, r.text
    return r.json()


def opened(api, **changes):
    return event_state(api, camp(api, **changes), "REGISTRATION_OPEN")


def registered(api, event):
    r = api["client"].post(
        f"/api/v1/events/{event['id']}/registrations", headers=auth(api), json={}
    )
    assert r.status_code == 201, r.text
    return r.json()


def selected(api, event):
    reg = registered(api, event)
    r = api["client"].patch(
        f"/api/v1/events/{event['id']}/registrations/{reg['id']}",
        headers=auth(api, "Domain Lead"),
        json={"status": "SELECTED", "version": 1},
    )
    assert r.status_code == 200, r.text
    return r.json()


def allocation(api, event, reg):
    r = api["client"].post(
        f"/api/v1/events/{event['id']}/allocations",
        headers=auth(api, "Domain Lead"),
        json={
            "registration_id": reg["id"],
            "responsibility": "Setup",
            "starts_at": event["starts_at"],
            "ends_at": event["ends_at"],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def task(api, **changes):
    r = api["client"].post(
        "/api/v1/tasks",
        headers=auth(api, "Domain Lead"),
        json={"domain_id": api["domain_id"], "title": "Synthetic task", **changes},
    )
    assert r.status_code == 201, r.text
    return r.json()


def assigned(api, t, version=0):
    r = api["client"].post(
        f"/api/v1/tasks/{t['id']}/assignees",
        headers=auth(api, "Domain Lead"),
        json={"user_id": str(api["accounts"]["Volunteer"]["id"]), "version": version},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_event_lifecycle_history_versions_cancel_reason(api):
    e = camp(api)
    path = f"/api/v1/events/{e['id']}"
    assert (
        api["client"]
        .post(
            path + "/state",
            headers=auth(api, "Domain Lead"),
            json={"status": "COMPLETED", "version": 1},
        )
        .status_code
        == 422
    )
    e = event_state(api, e, "REGISTRATION_OPEN")
    assert (
        api["client"]
        .post(
            path + "/state",
            headers=auth(api, "Domain Lead"),
            json={"status": "CANCELLED", "version": 1, "reason": "Synthetic cancellation"},
        )
        .status_code
        == 409
    )
    assert (
        api["client"]
        .post(
            path + "/state",
            headers=auth(api, "Domain Lead"),
            json={"status": "CANCELLED", "version": 2, "reason": "x"},
        )
        .status_code
        == 422
    )
    e = event_state(api, e, "REGISTRATION_CLOSED")
    e = event_state(api, e, "ONGOING")
    event_state(api, e, "COMPLETED")
    history = api["client"].get(path + "/history", headers=auth(api, "Domain Lead")).json()["items"]
    assert len(history) == 5
    assert api["client"].get(path + "/history", headers=auth(api)).status_code == 403


def test_event_scope_permission_and_inactive_membership(api):
    e = camp(api)
    with api["engine"].begin() as conn:
        other = conn.execute(
            text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")
        ).scalar_one()
    assert (
        api["client"]
        .post(
            "/api/v1/events",
            headers=auth(api, "Domain Lead"),
            json=event_data(api, domain_id=str(other)),
        )
        .status_code
        == 404
    )
    assert (
        api["client"].post("/api/v1/events", headers=auth(api), json=event_data(api)).status_code
        == 403
    )
    assert api["client"].get(f"/api/v1/events/{e['id']}", headers=auth(api)).status_code == 200
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:user"),
            {"user": api["accounts"]["Volunteer"]["id"]},
        )
    assert api["client"].get(f"/api/v1/events/{e['id']}", headers=auth(api)).status_code == 404


def test_registration_window_duplicate_and_owner_spoof(api):
    e = camp(api)
    path = f"/api/v1/events/{e['id']}/registrations"
    assert api["client"].post(path, headers=auth(api), json={}).status_code == 409
    e = event_state(api, e, "REGISTRATION_OPEN")
    r = registered(api, e)
    assert api["client"].post(path, headers=auth(api), json={}).status_code == 409
    assert (
        api["client"]
        .post(path, headers=auth(api), json={"user_id": str(api["accounts"]["Coordinator"]["id"])})
        .status_code
        == 403
    )
    assert (
        api["client"]
        .patch(path + "/" + r["id"], headers=auth(api), json={"status": "SELECTED", "version": 1})
        .status_code
        == 403
    )
    assert (
        api["client"]
        .patch(path + "/" + r["id"], headers=auth(api), json={"status": "CANCELLED", "version": 1})
        .status_code
        == 200
    )


def test_capacity_concurrent_registrations_and_waitlist(api):
    from yrc.cli import create_member
    from yrc.modules.access.policy import Principal
    from yrc.modules.events.contracts import RegistrationCreate
    from yrc.modules.events.service import register

    e = opened(api, volunteer_target=1)
    with api["engine"].begin() as conn:
        other = create_member(
            conn,
            name="Synthetic Other",
            email="other@example.org",
            phone="+910000000001",
            role="Volunteer",
            password="test-password",
        )
    users = [api["accounts"]["Volunteer"]["id"], other]

    def run(user):
        actor = Principal(
            user,
            uuid4(),
            "Volunteer",
            frozenset({"events.view", "events.register"}),
            frozenset({UUID(api["domain_id"])}),
        )
        return register(api["engine"], actor, UUID(e["id"]), RegistrationCreate()).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, users)) == ["REGISTERED", "WAITLISTED"]
    assert scalar(api, "SELECT COUNT(*) FROM event_registrations WHERE status='REGISTERED'") == 1
    wait = scalar(api, "SELECT id FROM event_registrations WHERE status='WAITLISTED'")
    assert (
        api["client"]
        .patch(
            f"/api/v1/events/{e['id']}/registrations/{wait}",
            headers=auth(api, "Coordinator"),
            json={"status": "SELECTED", "version": 1},
        )
        .status_code
        == 409
    )


def test_donor_registration_is_manager_scoped_and_minimized(api):
    donor, data = create_donor(api)
    e = opened(api)
    path = f"/api/v1/events/{e['id']}/registrations"
    body = {"registration_type": "DONOR", "donor_profile_id": donor["id"]}
    assert api["client"].post(path, headers=auth(api), json=body).status_code == 403
    r = api["client"].post(path, headers=auth(api, "Domain Lead"), json=body)
    assert r.status_code == 201, r.text
    assert data["email"] not in r.text and data["phone"] not in r.text
    assert api["client"].get(path, headers=auth(api)).json()["items"] == []


def test_allocation_requires_selection_tracks_own_response_and_assignment(api):
    e = opened(api)
    reg = registered(api, e)
    path = f"/api/v1/events/{e['id']}/allocations"
    body = {
        "registration_id": reg["id"],
        "responsibility": "Setup",
        "starts_at": e["starts_at"],
        "ends_at": e["ends_at"],
    }
    assert api["client"].post(path, headers=auth(api, "Domain Lead"), json=body).status_code == 422
    assert (
        api["client"]
        .patch(
            f"/api/v1/events/{e['id']}/registrations/{reg['id']}",
            headers=auth(api, "Domain Lead"),
            json={"status": "SELECTED", "version": 1},
        )
        .status_code
        == 200
    )
    a = allocation(api, e, reg)
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 1
    assert api["client"].post(path, headers=auth(api, "Domain Lead"), json=body).status_code == 409
    r = api["client"].patch(
        path + "/" + a["id"], headers=auth(api), json={"status": "ACCEPTED", "version": 1}
    )
    assert r.status_code == 200, r.text
    assert (
        api["client"]
        .patch(path + "/" + a["id"], headers=auth(api), json={"status": "COMPLETED", "version": 2})
        .status_code
        == 200
    )
    own = api["client"].get("/api/v1/me/assignments", headers=auth(api)).json()["items"]
    assert any(i["source"] == "EVENT" for i in own)


def test_event_cancellation_preserves_and_cancels_allocations(api):
    e = opened(api)
    a = allocation(api, e, selected(api, e))
    event_state(api, e, "CANCELLED", reason="Synthetic weather cancellation")
    assert scalar(api, "SELECT status FROM event_allocations") == "CANCELLED"
    assert scalar(api, "SELECT status FROM event_registrations") == "CANCELLED"
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 2
    assert scalar(api, "SELECT COUNT(*) FROM event_allocations") == 1
    assert a["id"]


def test_task_owner_lifecycle_and_scope(api):
    t = task(api)
    path = f"/api/v1/tasks/{t['id']}"
    assert api["client"].get(path, headers=auth(api)).status_code == 404
    a = assigned(api, t)
    assert a["assigned_by_user_id"] == str(api["accounts"]["Domain Lead"]["id"])
    assert api["client"].get(path, headers=auth(api)).status_code == 200
    own = f"{path}/assignees/{api['accounts']['Volunteer']['id']}"
    assert (
        api["client"]
        .patch(own, headers=auth(api), json={"status": "COMPLETED", "version": 1})
        .status_code
        == 422
    )
    assert (
        api["client"]
        .patch(own, headers=auth(api), json={"status": "ACCEPTED", "version": 1})
        .status_code
        == 200
    )
    assert scalar(api, "SELECT status FROM tasks") == "IN_PROGRESS"
    assert (
        api["client"]
        .patch(own, headers=auth(api), json={"status": "COMPLETED", "version": 2})
        .status_code
        == 200
    )
    assert scalar(api, "SELECT status FROM tasks") == "COMPLETED"
    assert scalar(api, "SELECT COUNT(*) FROM task_activity") == 6


def test_task_reassignment_cancel_history_and_notifications(api):
    t = task(api)
    assigned(api, t)
    own = f"/api/v1/tasks/{t['id']}/assignees/{api['accounts']['Volunteer']['id']}"
    assert (
        api["client"]
        .patch(own, headers=auth(api), json={"status": "DECLINED", "version": 1})
        .status_code
        == 200
    )
    assigned(api, t, 2)
    assert scalar(api, "SELECT COUNT(*) FROM task_assignees") == 1
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 2
    assert (
        api["client"]
        .post(
            f"/api/v1/tasks/{t['id']}/state",
            headers=auth(api, "Domain Lead"),
            json={"status": "CANCELLED", "version": 1, "reason": "Synthetic task cancellation"},
        )
        .status_code
        == 200
    )
    assert scalar(api, "SELECT assignment_status FROM task_assignees") == "CANCELLED"
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 3


def test_inactive_member_assignment_and_cross_domain_task_denied(api):
    t = task(api)
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:id"),
            {"id": api["accounts"]["Volunteer"]["id"]},
        )
        other = conn.execute(
            text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")
        ).scalar_one()
    assert (
        api["client"]
        .post(
            f"/api/v1/tasks/{t['id']}/assignees",
            headers=auth(api, "Domain Lead"),
            json={"user_id": str(api["accounts"]["Volunteer"]["id"])},
        )
        .status_code
        == 422
    )
    assert (
        api["client"]
        .post(
            "/api/v1/tasks",
            headers=auth(api, "Domain Lead"),
            json={"title": "Synthetic", "domain_id": str(other)},
        )
        .status_code
        == 404
    )
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 0


def test_task_assignment_notification_rollback(api):
    from yrc.core.errors import ServiceError
    from yrc.modules.access.policy import Principal
    from yrc.modules.tasks.contracts import Assign
    from yrc.modules.tasks.service import assign

    t = task(api)
    with api["engine"].begin() as conn:
        conn.execute(
            text("""CREATE FUNCTION fail_delivery() RETURNS trigger LANGUAGE plpgsql AS $$
         BEGIN RAISE EXCEPTION 'Synthetic outbox failure'; END $$""")
        )
        conn.execute(
            text(
                "CREATE TRIGGER fail_delivery BEFORE INSERT ON notification_outbox "
                "FOR EACH ROW EXECUTE FUNCTION fail_delivery()"
            )
        )
    actor = Principal(
        api["accounts"]["Domain Lead"]["id"],
        uuid4(),
        "Domain Lead",
        frozenset({"tasks.manage"}),
        frozenset({UUID(api["domain_id"])}),
    )
    with pytest.raises((DBAPIError, ServiceError)):
        assign(
            api["engine"], actor, UUID(t["id"]), Assign(user_id=api["accounts"]["Volunteer"]["id"])
        )
    assert scalar(api, "SELECT COUNT(*) FROM task_assignees") == 0
    assert scalar(api, "SELECT COUNT(*) FROM task_activity") == 1
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 0


def test_reports_history_guards_and_contracts(api):
    e = opened(api)
    registered(api, e)
    t = task(api, event_id=e["id"])
    assigned(api, t)
    report = api["client"].get(f"/api/v1/events/{e['id']}/report", headers=auth(api, "Domain Lead"))
    assert report.status_code == 200, report.text
    assert report.json() == {
        "registrations": {"REGISTERED": 1},
        "allocations": {},
        "tasks": {"OPEN": 1},
    }
    for sql in [
        "DELETE FROM event_activity",
        "TRUNCATE task_activity",
        "UPDATE task_activity SET event_type='FAKE'",
        "DELETE FROM events",
    ]:
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(sql))
    schema = api["client"].get("/api/openapi.json").json()
    for path in ["/events", "/events/{event_id}/allocations", "/tasks", "/tasks/report"]:
        assert "/api/v1" + path in schema["paths"]


def test_upgrade_0008_preserves_legacy_unknown_domains(api):
    from alembic import command
    from migration_support import previous_revision

    from yrc.cli import create_member

    with previous_revision(api, "0008") as (engine, cfg):
        with engine.begin() as conn:
            user = create_member(
                conn,
                name="Synthetic manager",
                email="manager@example.org",
                phone="+910000000000",
                role="Domain Lead",
                password="test-password",
            )
            e = conn.execute(
                text(
                    "INSERT INTO events(title,event_type,starts_at,created_by_user_id) "
                    "VALUES ('Legacy','OTHER',NOW(),:user) RETURNING id"
                ),
                {"user": user},
            ).scalar_one()
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0009")
            legacy = (
                conn.execute(text("SELECT * FROM events WHERE id=:id"), {"id": e}).mappings().one()
            )
            assert legacy["domain_id"] is None and legacy["status"] == "PLANNED"
            assert conn.execute(text("SELECT COUNT(*) FROM event_activity")).scalar_one() == 0


def test_concurrent_allocations_for_same_volunteer_cannot_overlap(api):
    from yrc.core.errors import ServiceError
    from yrc.modules.access.policy import Principal
    from yrc.modules.events.contracts import AllocationCreate
    from yrc.modules.events.service import allocate

    first = opened(api)
    # Exact same interval, separate events; lock must be by volunteer, not just event.
    second = opened(api, starts_at=first["starts_at"], ends_at=first["ends_at"])
    regs = [selected(api, first), selected(api, second)]
    actor = Principal(
        api["accounts"]["Domain Lead"]["id"],
        uuid4(),
        "Domain Lead",
        frozenset({"events.manage"}),
        frozenset({UUID(api["domain_id"])}),
    )

    def run(pair):
        event, reg = pair
        try:
            allocate(
                api["engine"],
                actor,
                UUID(event["id"]),
                AllocationCreate(
                    registration_id=reg["id"],
                    responsibility="Setup",
                    starts_at=event["starts_at"],
                    ends_at=event["ends_at"],
                ),
            )
            return 201
        except ServiceError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, zip([first, second], regs, strict=True))) == [201, 409]
    assert scalar(api, "SELECT COUNT(*) FROM event_allocations") == 1
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 1


def test_direct_sql_capacity_and_shift_guards(api):
    e = opened(api, volunteer_target=0)
    reg = registered(api, e)
    assert reg["status"] == "WAITLISTED"
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE event_registrations SET status='SELECTED' WHERE id=:id"), {"id": reg["id"]}
        )
    assert scalar(api, "SELECT status FROM event_registrations") == "WAITLISTED"


def test_task_report_and_volunteer_counts(api):
    t = task(api)
    assigned(api, t)
    headers = auth(api, "Domain Lead")
    r = api["client"].get("/api/v1/tasks/report?domain_id=" + api["domain_id"], headers=headers)
    assert r.status_code == 200 and r.json()["counts"] == {"OPEN": 1}
    members = (
        api["client"]
        .get("/api/v1/volunteers?domain_id=" + api["domain_id"], headers=headers)
        .json()
    )
    assert members["items"][0]["task_assignments"] == 1


def test_task_assignment_concurrent_duplicate_and_revoked_permission(api):
    from yrc.core.errors import ServiceError
    from yrc.modules.access.policy import Principal
    from yrc.modules.tasks.contracts import Assign
    from yrc.modules.tasks.service import assign

    t = task(api)
    actor = Principal(
        api["accounts"]["Domain Lead"]["id"],
        uuid4(),
        "Domain Lead",
        frozenset({"tasks.manage"}),
        frozenset({UUID(api["domain_id"])}),
    )
    data = Assign(user_id=api["accounts"]["Volunteer"]["id"])

    def run(_):
        try:
            assign(api["engine"], actor, UUID(t["id"]), data)
            return 201
        except ServiceError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, range(2))) == [201, 409]
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 1
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "DELETE FROM role_permissions WHERE permission_key='tasks.manage' "
                "AND role_id=(SELECT id FROM roles WHERE name='Domain Lead')"
            )
        )
    assert (
        api["client"]
        .post(
            "/api/v1/tasks",
            headers=auth(api, "Domain Lead"),
            json={"domain_id": api["domain_id"], "title": "Denied"},
        )
        .status_code
        == 403
    )


@pytest.mark.parametrize(
    "previous,next_state",
    [
        ("REGISTERED", "SELECTED"),
        ("REGISTERED", "WAITLISTED"),
        ("REGISTERED", "REJECTED"),
        ("REGISTERED", "CANCELLED"),
        ("WAITLISTED", "SELECTED"),
        ("WAITLISTED", "REJECTED"),
        ("WAITLISTED", "CANCELLED"),
        ("SELECTED", "ATTENDED"),
        ("SELECTED", "CANCELLED"),
    ],
)
def test_registration_transition_matrix(api, previous, next_state):
    e = opened(api)
    reg = registered(api, e)
    path = f"/api/v1/events/{e['id']}/registrations/{reg['id']}"
    headers = auth(api, "Domain Lead")
    if previous != "REGISTERED":
        r = api["client"].patch(
            path, headers=headers, json={"status": previous, "version": reg["version"]}
        )
        assert r.status_code == 200, r.text
        reg = r.json()
    if next_state == "ATTENDED":
        e = event_state(api, e, "REGISTRATION_CLOSED")
        event_state(api, e, "ONGOING")
    r = api["client"].patch(
        path, headers=headers, json={"status": next_state, "version": reg["version"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == next_state
    assert scalar(api, "SELECT COUNT(*) FROM event_registrations") == 1


def test_edits_validate_versions_capacity_and_assignment_owner(api):
    e = opened(api)
    registered(api, e)
    fields = event_data(
        api,
        starts_at=e["starts_at"],
        ends_at=e["ends_at"],
        registration_opens_at=e["registration_opens_at"],
        registration_closes_at=e["registration_closes_at"],
    )
    fields.pop("domain_id")
    assert (
        api["client"]
        .patch(
            f"/api/v1/events/{e['id']}",
            headers=auth(api, "Domain Lead"),
            json={**fields, "volunteer_target": 0, "version": e["version"]},
        )
        .status_code
        == 409
    )
    t = task(api)
    assigned(api, t)
    path = f"/api/v1/tasks/{t['id']}"
    changed = api["client"].patch(
        path,
        headers=auth(api, "Domain Lead"),
        json={"title": "Updated", "priority": "URGENT", "version": 1},
    )
    assert changed.status_code == 200 and changed.json()["priority"] == "URGENT"
    assert (
        api["client"]
        .patch(
            path + "/assignees/" + str(uuid4()),
            headers=auth(api),
            json={"status": "ACCEPTED", "version": 1},
        )
        .status_code
        == 404
    )
