from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from donation_support import auth, scalar
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration


def meeting_data(api, **changes):
    start = datetime.now(UTC) + timedelta(days=2)
    return {
        "domain_id": api["domain_id"],
        "title": "Synthetic meeting",
        "meeting_mode": "ONLINE",
        "meeting_url": "https://example.org/private-meeting",
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=1)).isoformat(),
        "is_mandatory": True,
        **changes,
    }


def draft(api, **changes):
    response = api["client"].post(
        "/api/v1/meetings", headers=auth(api, "Domain Lead"), json=meeting_data(api, **changes)
    )
    assert response.status_code == 201, response.text
    return response.json()


def scheduled(api, **changes):
    meeting = draft(api, **changes)
    response = api["client"].post(
        f"/api/v1/meetings/{meeting['id']}/state",
        headers=auth(api, "Domain Lead"),
        json={"status": "SCHEDULED", "version": 1},
    )
    assert response.status_code == 200, response.text
    return response.json()


def absence(api, meeting):
    response = api["client"].post(
        f"/api/v1/meetings/{meeting['id']}/absence-requests",
        headers=auth(api),
        json={"reason": "Private synthetic absence explanation"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_audience_snapshot_and_urls_are_private(api):
    meeting = draft(api)
    path = f"/api/v1/meetings/{meeting['id']}"
    assert api["client"].get(path, headers=auth(api)).status_code == 404
    r = api["client"].post(
        path + "/state",
        headers=auth(api, "Domain Lead"),
        json={"status": "SCHEDULED", "version": 1},
    )
    assert r.status_code == 200, r.text
    assert scalar(api, "SELECT COUNT(*) FROM meeting_recipients") == 5
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 5
    assert api["client"].get(path, headers=auth(api)).json()["meeting_url"].startswith("https://")
    messages = api["client"].get("/api/v1/notifications", headers=auth(api)).text
    assert "private-meeting" not in messages
    assert api["client"].get(path + "/audience", headers=auth(api)).status_code == 403


def test_selected_only_audience_and_cross_domain_target_denial(api):
    from yrc.cli import create_member

    selected = api["accounts"]["Volunteer"]["id"]
    meeting = scheduled(
        api, audience={"include_domain_members": False, "user_ids": [str(selected)]}
    )
    assert scalar(api, "SELECT COUNT(*) FROM meeting_recipients") == 1
    assert (
        api["client"]
        .get(f"/api/v1/meetings/{meeting['id']}", headers=auth(api, "Coordinator"))
        .status_code
        == 200
    )
    with api["engine"].begin() as conn:
        other = conn.execute(
            text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")
        ).scalar_one()
        outsider = create_member(
            conn,
            name="Outsider",
            email="outsider@example.org",
            phone="+910000000001",
            role="Volunteer",
            password="test-password",
        )
        conn.execute(
            text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:id"), {"id": outsider}
        )
        conn.execute(
            text("INSERT INTO user_domains(user_id,domain_id) VALUES (:id,:domain)"),
            {"id": outsider, "domain": other},
        )
    assert (
        api["client"]
        .post(
            "/api/v1/meetings",
            headers=auth(api, "Domain Lead"),
            json=meeting_data(api, audience={"domain_ids": [str(other)]}),
        )
        .status_code
        == 404
    )
    assert (
        api["client"]
        .post(
            "/api/v1/meetings",
            headers=auth(api, "Domain Lead"),
            json=meeting_data(
                api, audience={"include_domain_members": False, "user_ids": [str(outsider)]}
            ),
        )
        .status_code
        == 404
    )


def test_role_filter_snapshot_is_stable_after_membership_changes(api):
    from yrc.cli import create_member

    with api["engine"].connect() as conn:
        role = conn.execute(text("SELECT id FROM roles WHERE name='Volunteer'")).scalar_one()
    meeting = scheduled(api, audience={"role_ids": [role]})
    assert scalar(api, "SELECT COUNT(*) FROM meeting_recipients") == 1
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:id"),
            {"id": api["accounts"]["Volunteer"]["id"]},
        )
        create_member(
            conn,
            name="Late Member",
            email="late@example.org",
            phone="+910000000001",
            role="Volunteer",
            password="test-password",
        )
    assert scalar(api, "SELECT COUNT(*) FROM meeting_recipients") == 1
    assert (
        api["client"].get(f"/api/v1/meetings/{meeting['id']}", headers=auth(api)).status_code == 200
    )
    assert scalar(api, "SELECT role_snapshot FROM meeting_recipients") == "Volunteer"


def test_volunteer_cannot_mark_present_and_manager_correction_requires_reason(api):
    start = datetime.now(UTC) - timedelta(hours=1)
    meeting = scheduled(
        api, starts_at=start.isoformat(), ends_at=(start + timedelta(hours=1)).isoformat()
    )
    target = api["accounts"]["Volunteer"]["id"]
    path = f"/api/v1/meetings/{meeting['id']}/attendance/{target}"
    assert (
        api["client"]
        .put(path, headers=auth(api), json={"attendance_status": "PRESENT"})
        .status_code
        == 403
    )
    first = api["client"].put(
        path, headers=auth(api, "Domain Lead"), json={"attendance_status": "PRESENT"}
    )
    assert first.status_code == 200, first.text
    assert (
        api["client"]
        .put(
            path, headers=auth(api, "Domain Lead"), json={"attendance_status": "LATE", "version": 1}
        )
        .status_code
        == 422
    )
    changed = api["client"].put(
        path,
        headers=auth(api, "Domain Lead"),
        json={"attendance_status": "LATE", "version": 1, "reason": "Synthetic timing correction"},
    )
    assert changed.status_code == 200, changed.text
    history = api["client"].get(path + "/history", headers=auth(api)).json()["items"]
    assert len(history) == 2 and history[0]["old_status"] == "PRESENT"
    assert (
        api["client"]
        .get(f"/api/v1/meetings/{meeting['id']}/attendance", headers=auth(api))
        .status_code
        == 403
    )


def test_absence_approval_is_atomic_excused_audited_and_private(api):
    meeting = scheduled(api)
    request = absence(api, meeting)
    path = f"/api/v1/meetings/{meeting['id']}/absence-requests"
    assert (
        api["client"].post(path, headers=auth(api), json={"reason": "Duplicate reason"}).status_code
        == 409
    )
    response = api["client"].patch(
        path + "/" + request["id"],
        headers=auth(api, "Domain Lead"),
        json={"status": "APPROVED", "version": 1, "reason": "Synthetic approval reason"},
    )
    assert response.status_code == 200, response.text
    assert scalar(api, "SELECT attendance_status FROM meeting_attendance") == "EXCUSED"
    assert scalar(api, "SELECT COUNT(*) FROM attendance_history") == 1
    assert scalar(api, "SELECT COUNT(*) FROM absence_history") == 2
    assert scalar(api, "SELECT COUNT(*) FROM notification_outbox") == 6
    assert (
        api["client"]
        .patch(
            path + "/" + request["id"],
            headers=auth(api, "Domain Lead"),
            json={"status": "REJECTED", "version": 2, "reason": "Synthetic rejection"},
        )
        .status_code
        == 409
    )
    with api["engine"].connect() as conn:
        audit = " ".join(
            str(x) for x in conn.execute(text("SELECT after_data FROM audit_logs")).scalars()
        )
    assert "Private synthetic" not in audit
    assert (
        "Private synthetic"
        not in api["client"].get("/api/v1/notifications", headers=auth(api)).text
    )


@pytest.mark.parametrize("decision", ["WITHDRAWN", "REJECTED"])
def test_absence_withdrawal_rejection_and_ownership(api, decision):
    meeting = scheduled(api)
    request = absence(api, meeting)
    path = f"/api/v1/meetings/{meeting['id']}/absence-requests/{request['id']}"
    if decision == "WITHDRAWN":
        headers = auth(api)
        body = {"status": decision, "version": 1}
    else:
        assert (
            api["client"]
            .patch(
                path,
                headers=auth(api),
                json={"status": "APPROVED", "version": 1, "reason": "Spoofed approval"},
            )
            .status_code
            == 403
        )
        headers = auth(api, "Coordinator")
        body = {"status": decision, "version": 1, "reason": "Synthetic decision reason"}
    response = api["client"].patch(path, headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert scalar(api, "SELECT COUNT(*) FROM meeting_attendance") == 0


def test_concurrent_absence_decisions_only_one_commits(api):
    from yrc.core.errors import ServiceError
    from yrc.modules.access.policy import Principal
    from yrc.modules.meetings.contracts import AbsenceTransition
    from yrc.modules.meetings.service import decide_absence

    meeting = scheduled(api)
    request = absence(api, meeting)
    actor = Principal(
        api["accounts"]["Domain Lead"]["id"],
        uuid4(),
        "Domain Lead",
        frozenset({"attendance.manage"}),
        frozenset({UUID(api["domain_id"])}),
    )

    def decide(status):
        try:
            decide_absence(
                api["engine"],
                actor,
                UUID(meeting["id"]),
                UUID(request["id"]),
                AbsenceTransition(status=status, version=1, reason="Synthetic decision reason"),
            )
            return 200
        except ServiceError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(decide, ["APPROVED", "REJECTED"])) == [200, 409]
    assert scalar(api, "SELECT COUNT(*) FROM absence_history") == 2
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 6


def test_approval_does_not_overwrite_existing_attendance(api):
    meeting = scheduled(api)
    request = absence(api, meeting)
    target = api["accounts"]["Volunteer"]["id"]
    r = api["client"].put(
        f"/api/v1/meetings/{meeting['id']}/attendance/{target}",
        headers=auth(api, "Domain Lead"),
        json={"attendance_status": "EXCUSED"},
    )
    assert r.status_code == 200, r.text
    r = api["client"].patch(
        f"/api/v1/meetings/{meeting['id']}/absence-requests/{request['id']}",
        headers=auth(api, "Domain Lead"),
        json={"status": "APPROVED", "version": 1, "reason": "Synthetic approval reason"},
    )
    assert r.status_code == 409
    assert scalar(api, "SELECT status FROM meeting_absence_requests") == "REQUESTED"
    assert scalar(api, "SELECT version FROM meeting_attendance") == 1


def test_schedule_and_absence_roll_back_with_notification_failure(api):
    from yrc.modules.access.policy import Principal
    from yrc.modules.meetings.contracts import MeetingTransition
    from yrc.modules.meetings.service import transition

    meeting = draft(api)
    with api["engine"].begin() as conn:
        conn.execute(
            text("""CREATE FUNCTION fail_snapshot_notify() RETURNS trigger LANGUAGE plpgsql
          AS $$ BEGIN RAISE EXCEPTION 'Synthetic delivery failure'; END $$""")
        )
        conn.execute(
            text(
                "CREATE TRIGGER fail_snapshot BEFORE INSERT ON notification_outbox "
                "FOR EACH ROW EXECUTE FUNCTION fail_snapshot_notify()"
            )
        )
    actor = Principal(
        api["accounts"]["Domain Lead"]["id"],
        uuid4(),
        "Domain Lead",
        frozenset({"meetings.manage"}),
        frozenset({UUID(api["domain_id"])}),
    )
    with pytest.raises(DBAPIError):
        transition(
            api["engine"],
            actor,
            UUID(meeting["id"]),
            MeetingTransition(status="SCHEDULED", version=1),
        )
    assert scalar(api, "SELECT status FROM meetings") == "DRAFT"
    assert scalar(api, "SELECT COUNT(*) FROM meeting_recipients") == 0
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 0


def test_audience_history_and_attendance_sql_guards(api):
    meeting = scheduled(api)
    for statement in [
        "DELETE FROM meeting_recipients",
        "TRUNCATE meeting_recipients",
        "UPDATE meeting_recipients SET role_snapshot='fake'",
        "DELETE FROM meeting_activity",
        "TRUNCATE meeting_audience_domains",
    ]:
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(statement))
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(
            text(
                "INSERT INTO meeting_attendance(meeting_id,user_id,attendance_status,"
                "marked_by_user_id) VALUES (:meeting,:user,'EXCUSED',:actor)"
            ),
            {
                "meeting": meeting["id"],
                "user": api["accounts"]["Volunteer"]["id"],
                "actor": api["accounts"]["Domain Lead"]["id"],
            },
        )


def test_meeting_correction_lifecycle_assignment_and_report_contract(api):
    meeting = scheduled(api)
    path = f"/api/v1/meetings/{meeting['id']}"
    fields = meeting_data(api, starts_at=meeting["starts_at"], ends_at=meeting["ends_at"])
    fields.pop("domain_id")
    assert (
        api["client"]
        .patch(path, headers=auth(api, "Domain Lead"), json={**fields, "version": 2})
        .status_code
        == 422
    )
    correction = api["client"].patch(
        path,
        headers=auth(api, "Domain Lead"),
        json={
            **fields,
            "title": "Corrected meeting",
            "version": 2,
            "reason": "Synthetic title correction",
        },
    )
    assert correction.status_code == 200, correction.text
    own = api["client"].get("/api/v1/me/assignments", headers=auth(api)).json()["items"]
    assert len(own) == 1 and own[0]["source"] == "MEETING"
    assert "private-meeting" not in str(own)
    report = api["client"].get(path + "/report", headers=auth(api, "Domain Lead")).json()
    assert report["recipients"] == report["mandatory"] == 5
    assert report["attendance"] == {}
    schema = api["client"].get("/api/openapi.json").json()
    assert "/api/v1/meetings/{meeting_id}/attendance/{user_id}" in schema["paths"]
    r = api["client"].post(
        path + "/state",
        headers=auth(api, "Domain Lead"),
        json={"status": "CANCELLED", "version": 3, "reason": "Synthetic cancellation"},
    )
    assert r.status_code == 200, r.text


def test_upgrade_0009_preserves_legacy_meetings_without_fabricated_audience(api):
    from alembic import command
    from migration_support import previous_revision

    from yrc.cli import create_member

    with previous_revision(api, "0009") as (engine, cfg):
        with engine.begin() as conn:
            user = create_member(
                conn,
                name="Synthetic Manager",
                email="m@example.org",
                phone="+910000000000",
                role="Domain Lead",
                password="test-password",
            )
            record = conn.execute(
                text(
                    "INSERT INTO meetings(title,meeting_mode,venue,starts_at,"
                    "created_by_user_id) VALUES ('Legacy','OFFLINE','Hall',NOW(),:user) "
                    "RETURNING id"
                ),
                {"user": user},
            ).scalar_one()
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0010")
            old = (
                conn.execute(text("SELECT * FROM meetings WHERE id=:id"), {"id": record})
                .mappings()
                .one()
            )
            assert old["domain_id"] is None and old["status"] == "LEGACY"
            assert conn.execute(text("SELECT COUNT(*) FROM meeting_recipients")).scalar_one() == 0


def test_absence_approval_rolls_back_attendance_history_and_outbox(api):
    from yrc.modules.access.policy import Principal
    from yrc.modules.meetings.contracts import AbsenceTransition
    from yrc.modules.meetings.service import decide_absence

    meeting = scheduled(api)
    request = absence(api, meeting)
    with api["engine"].begin() as conn:
        conn.execute(
            text("""CREATE FUNCTION fail_absence_notify() RETURNS trigger LANGUAGE plpgsql
          AS $$ BEGIN RAISE EXCEPTION 'Synthetic failure'; END $$""")
        )
        conn.execute(
            text(
                "CREATE TRIGGER fail_absence_notify BEFORE INSERT ON notification_outbox "
                "FOR EACH ROW EXECUTE FUNCTION fail_absence_notify()"
            )
        )
    actor = Principal(
        api["accounts"]["Domain Lead"]["id"],
        uuid4(),
        "Domain Lead",
        frozenset({"attendance.manage"}),
        frozenset({UUID(api["domain_id"])}),
    )
    with pytest.raises(DBAPIError):
        decide_absence(
            api["engine"],
            actor,
            UUID(meeting["id"]),
            UUID(request["id"]),
            AbsenceTransition(status="APPROVED", version=1, reason="Synthetic approval reason"),
        )
    assert scalar(api, "SELECT status FROM meeting_absence_requests") == "REQUESTED"
    assert scalar(api, "SELECT COUNT(*) FROM absence_history") == 1
    assert scalar(api, "SELECT COUNT(*) FROM attendance_history") == 0
    assert scalar(api, "SELECT COUNT(*) FROM meeting_attendance") == 0
    assert scalar(api, "SELECT COUNT(*) FROM notifications") == 5


def test_sql_approval_requires_excused_attendance_and_history_is_immutable(api):
    meeting = scheduled(api)
    request = absence(api, meeting)
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(
            text(
                "UPDATE meeting_absence_requests SET status='APPROVED',"
                "decided_by_user_id=:actor,decided_at=NOW(),decision_reason='Synthetic reason' "
                "WHERE id=:id"
            ),
            {"id": request["id"], "actor": api["accounts"]["Domain Lead"]["id"]},
        )
    for statement in [
        "DELETE FROM absence_history",
        "UPDATE absence_history SET new_status='APPROVED'",
        "TRUNCATE absence_history",
    ]:
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(statement))


def test_outside_audience_cannot_see_meeting_or_other_absence(api):
    from yrc.cli import create_member

    meeting = scheduled(
        api,
        audience={
            "include_domain_members": False,
            "user_ids": [str(api["accounts"]["Volunteer"]["id"])],
        },
    )
    request = absence(api, meeting)
    with api["engine"].begin() as conn:
        create_member(
            conn,
            name="Other Volunteer",
            email="other.private@example.org",
            phone="+910000000001",
            role="Volunteer",
            password="test-password",
        )
    r = api["client"].post(
        "/api/v1/auth/login",
        json={"email": "other.private@example.org", "password": "test-password"},
    )
    headers = {"Authorization": "Bearer " + r.json()["access_token"]}
    path = f"/api/v1/meetings/{meeting['id']}"
    assert api["client"].get(path, headers=headers).status_code == 404
    assert api["client"].get(path + "/absence-requests", headers=headers).status_code == 404
    assert (
        api["client"]
        .patch(
            path + "/absence-requests/" + request["id"],
            headers=headers,
            json={"status": "WITHDRAWN", "version": 1},
        )
        .status_code
        == 404
    )


def test_revoked_meeting_permission_and_mode_update(api):
    meeting = draft(api)
    fields = meeting_data(api, meeting_mode="OFFLINE", meeting_url=None, venue="Synthetic Hall")
    fields.pop("domain_id")
    path = f"/api/v1/meetings/{meeting['id']}"
    r = api["client"].patch(path, headers=auth(api, "Domain Lead"), json={**fields, "version": 1})
    assert r.status_code == 200 and r.json()["meeting_url"] is None
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "DELETE FROM role_permissions WHERE permission_key='meetings.manage' "
                "AND role_id=(SELECT id FROM roles WHERE name='Domain Lead')"
            )
        )
    assert (
        api["client"]
        .post(
            path + "/state",
            headers=auth(api, "Domain Lead"),
            json={"status": "SCHEDULED", "version": 2},
        )
        .status_code
        == 403
    )


def test_sql_scheduling_requires_snapshot(api):
    meeting = draft(api)
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE meetings SET status='SCHEDULED' WHERE id=:id"), {"id": meeting["id"]}
        )
    assert scalar(api, "SELECT status FROM meetings") == "DRAFT"


def test_meeting_with_attendance_cannot_be_rescheduled(api):
    start = datetime.now(UTC) - timedelta(hours=1)
    meeting = scheduled(
        api, starts_at=start.isoformat(), ends_at=(start + timedelta(hours=1)).isoformat()
    )
    target = api["accounts"]["Volunteer"]["id"]
    assert (
        api["client"]
        .put(
            f"/api/v1/meetings/{meeting['id']}/attendance/{target}",
            headers=auth(api, "Domain Lead"),
            json={"attendance_status": "PRESENT"},
        )
        .status_code
        == 200
    )
    fields = meeting_data(api)
    fields.pop("domain_id")
    response = api["client"].patch(
        f"/api/v1/meetings/{meeting['id']}",
        headers=auth(api, "Domain Lead"),
        json={**fields, "version": 2, "reason": "Synthetic rescheduling"},
    )
    assert response.status_code == 409


def test_revoked_own_attendance_permission_also_blocks_history(api):
    start = datetime.now(UTC) - timedelta(hours=1)
    meeting = scheduled(
        api, starts_at=start.isoformat(), ends_at=(start + timedelta(hours=1)).isoformat()
    )
    target = api["accounts"]["Volunteer"]["id"]
    path = f"/api/v1/meetings/{meeting['id']}/attendance/{target}"
    assert (
        api["client"]
        .put(path, headers=auth(api, "Domain Lead"), json={"attendance_status": "PRESENT"})
        .status_code
        == 200
    )
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                "DELETE FROM role_permissions WHERE permission_key='attendance.view_own' "
                "AND role_id=(SELECT id FROM roles WHERE name='Volunteer')"
            )
        )
    headers = auth(api)
    response = api["client"].get(path + "/history", headers=headers)
    assert response.status_code == 403


@pytest.mark.parametrize(
    "violation",
    [
        "decision_reason",
        "missing_end",
        "wrong_obligation",
        "outside_target",
        "historical_reschedule",
    ],
)
def test_sql_meeting_critical_guards(api, violation):
    if violation == "decision_reason":
        meeting = scheduled(api)
        request = absence(api, meeting)
        sql = """UPDATE meeting_absence_requests SET status='REJECTED',decided_at=NOW(),
          decided_by_user_id=:actor,decision_reason=NULL WHERE id=:id"""
        params = {"id": request["id"], "actor": api["accounts"]["Domain Lead"]["id"]}
    elif violation == "historical_reschedule":
        meeting = scheduled(api)
        target = api["accounts"]["Volunteer"]["id"]
        response = api["client"].put(
            f"/api/v1/meetings/{meeting['id']}/attendance/{target}",
            headers=auth(api, "Domain Lead"),
            json={"attendance_status": "EXCUSED"},
        )
        assert response.status_code == 200
        sql = (
            "UPDATE meetings SET starts_at=NOW()+INTERVAL '7 days',"
            "ends_at=NOW()+INTERVAL '8 days' WHERE id=:id"
        )
        params = {"id": meeting["id"]}
    else:
        meeting = draft(
            api,
            audience={
                "include_domain_members": False,
                "user_ids": [str(api["accounts"]["Volunteer"]["id"])],
            },
        )
        if violation == "missing_end":
            sql = "UPDATE meetings SET ends_at=NULL WHERE id=:id"
            params = {"id": meeting["id"]}
        else:
            role = "Coordinator" if violation == "outside_target" else "Volunteer"
            sql = """INSERT INTO meeting_recipients(meeting_id,user_id,
              role_snapshot,is_mandatory_snapshot) VALUES (:meeting,:user,:role,:mandatory)"""
            params = {
                "meeting": meeting["id"],
                "user": api["accounts"][role]["id"],
                "role": role,
                "mandatory": violation != "wrong_obligation",
            }
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(text(sql), params)


@pytest.mark.parametrize("bad_legacy_reason", [False, True])
def test_0011_upgrade_preserves_history_or_refuses_invalid_reason(api, bad_legacy_reason):
    from alembic import command
    from migration_support import previous_revision
    from psycopg.errors import CheckViolation

    from yrc.cli import create_member
    from yrc.modules.access.policy import Principal
    from yrc.modules.meetings.contracts import AbsenceCreate, MeetingCreate, MeetingTransition
    from yrc.modules.meetings.service import create, request_absence, transition

    with previous_revision(api, "0010") as (engine, cfg):
        with engine.begin() as conn:
            lead = create_member(
                conn,
                name="Synthetic Lead",
                email="lead@example.org",
                phone="+910000000000",
                role="Domain Lead",
                password="test-password",
            )
            volunteer = create_member(
                conn,
                name="Synthetic Member",
                email="v@example.org",
                phone="+910000000001",
                role="Volunteer",
                password="test-password",
            )
            domain = conn.execute(text("SELECT id FROM domains LIMIT 1")).scalar_one()
        manager = Principal(
            lead, uuid4(), "Domain Lead", frozenset({"meetings.manage"}), frozenset({domain})
        )
        member = Principal(
            volunteer,
            uuid4(),
            "Volunteer",
            frozenset({"meetings.view", "absence.request"}),
            frozenset({domain}),
        )
        meeting = create(engine, manager, MeetingCreate(**meeting_data({"domain_id": str(domain)})))
        transition(engine, manager, meeting.id, MeetingTransition(status="SCHEDULED", version=1))
        request = request_absence(
            engine, member, meeting.id, AbsenceCreate(reason="Synthetic absence reason")
        )
        if bad_legacy_reason:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE meeting_absence_requests SET status='REJECTED',"
                        "decided_by_user_id=:actor,decided_at=NOW(),decision_reason=NULL "
                        "WHERE id=:id"
                    ),
                    {"actor": lead, "id": request.id},
                )
        with engine.connect() as conn:
            before = [
                dict(r) for r in conn.execute(text("SELECT * FROM meeting_recipients")).mappings()
            ]
        if bad_legacy_reason:
            with pytest.raises(CheckViolation), engine.begin() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "0011")
        else:
            with engine.begin() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "0011")
        with engine.connect() as conn:
            assert [
                dict(r) for r in conn.execute(text("SELECT * FROM meeting_recipients")).mappings()
            ] == before
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
                "0010" if bad_legacy_reason else "0011"
            )
