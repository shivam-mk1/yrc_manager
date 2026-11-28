import pytest

pytestmark = pytest.mark.integration


def authorize(api, role):
    response = api["client"].post("/api/v1/auth/login", json={
        "email": api["accounts"][role]["email"], "password": "test-only-passphrase",
    })
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def invitation(api, headers, role="Volunteer"):
    return api["client"].post("/api/v1/auth/invitations", headers=headers, json={
        "email": "new.member@example.org", "role": role, "domain_id": api["domain_id"],
    })


def test_login_logout_and_token_is_hashed(api):
    from sqlalchemy import text
    headers = authorize(api, "Volunteer")
    token = headers["Authorization"].split()[1]
    with api["engine"].connect() as conn:
        stored = conn.execute(text("SELECT token_hash FROM auth_sessions")).scalar_one()
    assert stored != token and len(stored) == 64
    me = api["client"].get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role"] == "Volunteer"
    assert "password_hash" not in me.text
    assert me.headers["cache-control"] == "no-store"
    assert api["client"].post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert api["client"].get("/api/v1/auth/me", headers=headers).status_code == 401


def test_no_public_registration_and_protected_administration(api):
    client = api["client"]
    assert client.post("/api/v1/auth/register", json={}).status_code == 404
    assert client.get("/api/v1/users").status_code == 401
    assert client.get("/api/v1/users", headers=authorize(api, "Volunteer")).status_code == 403


def test_single_use_invitation_cannot_supply_own_role(api):
    client = api["client"]
    created = invitation(api, authorize(api, "YRC Admin"))
    assert created.status_code == 201, created.text
    token = created.json()["invitation_token"]
    data = {"token": token, "full_name": "New Member", "phone": "+919999999999",
            "is_student": True, "roll_number": "123456", "password": "new-long-passphrase"}
    invalid = client.post("/api/v1/auth/invitations/accept", json={**data, "role": "Super Admin"})
    assert invalid.status_code == 422
    assert "new-long-passphrase" not in invalid.text
    assert token not in invalid.text
    assert client.post("/api/v1/auth/invitations/accept", json=data).status_code == 201
    assert client.post("/api/v1/auth/invitations/accept", json=data).status_code == 400
    signed_in = client.post("/api/v1/auth/login", json={
        "email": "NEW.MEMBER@example.org", "password": data["password"],
    })
    assert signed_in.status_code == 200


def test_yrc_admin_cannot_promote_super_admin_or_modify_peers(api):
    admin = authorize(api, "YRC Admin")
    assert invitation(api, admin, "Super Admin").status_code == 403
    client = api["client"]
    peer = str(api["accounts"]["YRC Admin"]["id"])
    volunteer = str(api["accounts"]["Volunteer"]["id"])
    assert client.patch(f"/api/v1/users/{peer}", headers=admin,
                        json={"is_active": False}).status_code == 403
    assert client.patch(f"/api/v1/users/{volunteer}", headers=admin,
                        json={"role": "Super Admin"}).status_code == 403


def test_deactivation_revokes_existing_session(api):
    volunteer = authorize(api, "Volunteer")
    admin = authorize(api, "YRC Admin")
    user_id = api["accounts"]["Volunteer"]["id"]
    assert api["client"].patch(f"/api/v1/users/{user_id}", headers=admin,
                               json={"is_active": False}).status_code == 204
    assert api["client"].get("/api/v1/auth/me", headers=volunteer).status_code == 401


def test_expired_session_rejected(api):
    from sqlalchemy import text
    volunteer = authorize(api, "Volunteer")
    with api["engine"].begin() as conn:
        conn.execute(text("""
            UPDATE auth_sessions SET created_at = NOW() - INTERVAL '2 days',
                expires_at = NOW() - INTERVAL '1 day'
        """))
    assert api["client"].get("/api/v1/auth/me", headers=volunteer).status_code == 401


def test_failed_logins_are_durably_limited(api):
    client = api["client"]
    data = {"email": "absent@example.org", "password": "wrong-password"}
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json=data).status_code == 401
    assert client.post("/api/v1/auth/login", json=data).status_code == 429


def test_current_grants_and_coordinator_goodies_defaults(api):
    from sqlalchemy import text
    headers = authorize(api, "Coordinator")
    me = api["client"].get("/api/v1/auth/me", headers=headers).json()
    assert "request.tag_volunteers" in me["permissions"]
    assert "request.matches.manage" in me["permissions"]
    assert "goodies.view" in me["permissions"]
    assert "goodies.mark_provided" not in me["permissions"]
    with api["engine"].begin() as conn:
        conn.execute(text("""
            DELETE FROM role_permissions WHERE permission_key = 'request.tag_volunteers'
                AND role_id = (SELECT id FROM roles WHERE name = 'Coordinator')
        """))
    me = api["client"].get("/api/v1/auth/me", headers=headers).json()
    assert "request.tag_volunteers" not in me["permissions"]


def test_audit_is_append_only_and_contains_no_credentials(api):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    authorize(api, "YRC Admin")
    with api["engine"].connect() as conn:
        audit = conn.execute(text("SELECT after_data::text FROM audit_logs")).scalars().all()
    assert all("test-only-passphrase" not in row and "password_hash" not in row for row in audit)
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(text("DELETE FROM audit_logs"))


def test_database_rejects_requirement_without_slip_metadata(api):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("""
            INSERT INTO blood_requests(created_by_user_id, domain_id, patient_name,
                required_blood_group, component_type, units_required, hospital_name)
            VALUES (:user, :domain, 'Synthetic Patient', 'B+', 'RDP', 2, 'Synthetic Hospital')
        """), {"user": api["accounts"]["Volunteer"]["id"], "domain": api["domain_id"]})
