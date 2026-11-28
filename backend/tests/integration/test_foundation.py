from uuid import uuid4

import pytest

pytestmark = pytest.mark.integration


def auth(api, role):
    response = api["client"].post("/api/v1/auth/login", json={
        "email": api["accounts"][role]["email"], "password": "test-only-passphrase",
    })
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


@pytest.mark.parametrize("role", ["Volunteer", "Domain Lead", "Coordinator"])
@pytest.mark.parametrize("operation", ["users", "roles", "invite", "permissions", "audit"])
def test_operational_roles_cannot_call_admin_endpoints(api, role, operation):
    client, headers = api["client"], auth(api, role)
    if operation in {"users", "roles", "audit"}:
        response = client.get("/api/v1/" + operation, headers=headers)
    elif operation == "invite":
        response = client.post("/api/v1/auth/invitations", headers=headers, json={
            "email": "attempt@example.org", "role": "Volunteer", "domain_id": api["domain_id"],
        })
    else:
        response = client.put("/api/v1/roles/1/permissions", headers=headers, json={
            "permissions": ["users.manage"], "reason": "Unauthorized policy change",
        })
    assert response.status_code == 403


@pytest.mark.parametrize("role", ["Volunteer", "Domain Lead", "Coordinator"])
def test_operational_roles_cannot_modify_accounts(api, role):
    response = api["client"].patch(
        f'/api/v1/users/{api["accounts"]["Volunteer"]["id"]}', headers=auth(api, role),
        json={"role": "Super Admin"},
    )
    assert response.status_code == 403


def test_lead_coordinator_grants_and_routine_goodies_defaults(api):
    operations = {"request.manage", "request.tag_volunteers",
                  "request.matches.manage", "request.fulfillment.manage"}
    for role in ("Domain Lead", "Coordinator"):
        me = api["client"].get("/api/v1/auth/me", headers=auth(api, role)).json()
        assert operations <= set(me["permissions"])
        assert ("goodies.mark_provided" in me["permissions"]) == (role == "Domain Lead")
    for role in ("Volunteer", "YRC Admin", "Super Admin"):
        me = api["client"].get("/api/v1/auth/me", headers=auth(api, role)).json()
        assert "goodies.mark_provided" not in me["permissions"]


@pytest.mark.parametrize("kind", ["expired", "revoked", "inactive_issuer", "inactive_domain"])
def test_invalid_invitation_cannot_create_partial_accounts(api, kind):
    from sqlalchemy import text
    client = api["client"]
    response = client.post("/api/v1/auth/invitations", headers=auth(api, "YRC Admin"), json={
        "email": "rejected@example.org", "role": "Volunteer", "domain_id": api["domain_id"],
    })
    assert response.status_code == 201
    token, invite_id = response.json()["invitation_token"], response.json()["id"]
    with api["engine"].begin() as conn:
        if kind == "expired":
            conn.execute(text("""
                UPDATE member_invitations SET created_at = NOW() - INTERVAL '2 days',
                    expires_at = NOW() - INTERVAL '1 day' WHERE id = :id
            """), {"id": invite_id})
        elif kind == "revoked":
            conn.execute(text("UPDATE member_invitations SET revoked_at=NOW() WHERE id=:id"),
                         {"id": invite_id})
        elif kind == "inactive_issuer":
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"),
                         {"id": api["accounts"]["YRC Admin"]["id"]})
        else:
            conn.execute(text("UPDATE domains SET is_active=false WHERE id=:id"),
                         {"id": api["domain_id"]})
    response = client.post("/api/v1/auth/invitations/accept", json={
        "token": token, "full_name": "Rejected Member", "phone": "+919999999999",
        "is_student": False, "password": "not-an-accepted-passphrase",
    })
    assert response.status_code == 400
    with api["engine"].connect() as conn:
        assert conn.execute(text("""
            SELECT COUNT(*) FROM people WHERE email='rejected@example.org'
        """)).scalar_one() == 0
        assert conn.execute(text("""
            SELECT accepted_at FROM member_invitations WHERE id=:id
        """), {"id": invite_id}).scalar_one() is None


def test_clean_migrations_and_reapplying_head(api):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect, text

    from yrc.core.db import SCHEMA_REVISION

    cfg = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    with api["engine"].begin() as conn:
        cfg.attributes["connection"] = conn
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() \
            == SCHEMA_REVISION
        before = set(inspect(conn).get_table_names())
        assert {"donations", "blood_requests", "auth_sessions", "roles", "restore_logs"} <= before
        command.upgrade(cfg, "head")
        assert set(inspect(conn).get_table_names()) == before


def test_foreign_key_rejects_missing_person(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError) as caught, api["engine"].begin() as conn:
        conn.execute(text("""
            INSERT INTO users(person_id,role_id,login_email)
            SELECT :person,id,'invalid@example.org' FROM roles WHERE name='Volunteer'
        """), {"person": uuid4()})
    assert caught.value.orig.sqlstate == "23503"


def test_unique_domain_and_normalized_login(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError) as caught, api["engine"].begin() as conn:
        conn.execute(text("INSERT INTO domains(name) VALUES ('Blood Donation')"))
    assert caught.value.orig.sqlstate == "23505"
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("""
            UPDATE users SET login_email='VOLUNTEER@example.org' WHERE id=:id
        """), {"id": api["accounts"]["Volunteer"]["id"]})


def test_failed_multi_record_operation_rolls_back(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    marker = uuid4()
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("INSERT INTO domains(id,name) VALUES (:id,'Rollback marker')"),
                     {"id": marker})
        conn.execute(text("INSERT INTO user_domains(user_id,domain_id) VALUES (:user,:domain)"),
                     {"user": uuid4(), "domain": marker})
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM domains WHERE id=:id"),
                            {"id": marker}).scalar_one() == 0


def test_user_person_domain_relationships_and_restrict_delete(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    with api["engine"].connect() as conn:
        person_id = conn.execute(text("""
            SELECT p.id FROM users u JOIN people p ON p.id=u.person_id
            JOIN user_domains ud ON ud.user_id=u.id JOIN domains d ON d.id=ud.domain_id
            WHERE u.id=:id AND d.name='Blood Donation'
        """), {"id": api["accounts"]["Volunteer"]["id"]}).scalar_one()
    with pytest.raises(IntegrityError) as caught, api["engine"].begin() as conn:
        conn.execute(text("DELETE FROM people WHERE id=:id"), {"id": person_id})
    assert caught.value.orig.sqlstate == "23503"


def test_request_slip_foreign_key_rejects_nonexistent_file(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError) as caught, api["engine"].begin() as conn:
        conn.execute(text("""
            INSERT INTO blood_requests(created_by_user_id,domain_id,requisition_file_id,
                patient_name,required_blood_group,component_type,units_required,hospital_name)
            VALUES (:user,:domain,:file,'Synthetic Patient','B+','RDP',1,'Synthetic Hospital')
        """), {"user": api["accounts"]["Volunteer"]["id"],
               "domain": api["domain_id"], "file": uuid4()})
    assert caught.value.orig.sqlstate == "23503"


def test_readiness_requires_database_and_current_migrations(api):
    from sqlalchemy import text
    client = api["client"]
    assert client.get("/health/live").json() == {"status": "ok"}
    response = client.get("/health/ready")
    assert response.status_code == 200 and response.json() == {"status": "ready"}
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num='outdated'"))
    response = client.get("/health/ready")
    assert response.status_code == 503 and response.json() == {"status": "unavailable"}


def test_readiness_without_migration_table(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        conn.execute(text("DROP TABLE alembic_version"))
    assert api["client"].get("/health/live").status_code == 200
    assert api["client"].get("/health/ready").status_code == 503
