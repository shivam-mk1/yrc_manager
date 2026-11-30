from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from donation_support import auth, completed, identity, record, reject_audit, scalar

from yrc.modules.donors.intervals import organization_today

pytestmark = pytest.mark.integration


def test_self_uses_session_and_reuses_account_person(api):
    row = completed(api)
    user = api["accounts"]["Volunteer"]
    assert row["self_donor_user_id"] == str(user["id"])
    assert row["recorded_by_user_id"] == str(user["id"]) and row["arranged_by_user_id"] is None
    assert row["email_snapshot"] == user["email"] and row["goodies_status"] == "PENDING"
    assert row["photo_file_id"] is None and row["interval_months_applied"] == 3
    assert scalar(api, "SELECT COUNT(*) FROM people") == 5
    assert scalar(api, """SELECT dp.person_id=u.person_id FROM donor_profiles dp
                          CROSS JOIN users u WHERE dp.id=:donor AND u.id=:user""",
                  donor=row["donor_profile_id"], user=user["id"])
    assert api["client"].get("/api/v1/donors/" + row["donor_profile_id"],
                             headers=auth(api)).status_code == 200


@pytest.mark.parametrize("field", ["self_donor_user_id", "recorded_by_user_id",
                                   "arranged_by_user_id", "donor_profile_id", "person_id"])
def test_client_cannot_spoof_donation_attribution(api, field):
    response = record(api, **{field: str(api["accounts"]["Domain Lead"]["id"])})
    assert response.status_code == 422
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 0


def test_arranged_without_donor_manage_and_safe_reuse(api):
    data = identity(is_student=True, roll_number="SYNTHETIC-24002")
    row = completed(api, donation_type="ARRANGED", self_profile=None, donor=data)
    assert row["self_donor_user_id"] is None
    assert row["arranged_by_user_id"] == str(api["accounts"]["Volunteer"]["id"])
    assert row["roll_number_snapshot"] == data["roll_number"]
    collision = record(api, donation_type="ARRANGED", self_profile=None, donor=data)
    assert collision.status_code == 409
    reused = completed(api, donation_type="ARRANGED", self_profile=None, donor=data,
                       donor_profile_id=row["donor_profile_id"])
    assert reused["donor_profile_id"] == row["donor_profile_id"]
    assert scalar(api, "SELECT COUNT(*) FROM donor_profiles") == 1


@pytest.mark.parametrize("changes", [
    {"full_name": " "}, {"email": " "}, {"phone": " "},
    {"is_student": True, "roll_number": None},
])
def test_arranged_missing_identity_rejected(api, changes):
    assert record(api, donation_type="ARRANGED", self_profile=None,
                  donor=identity(**changes)).status_code == 422
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 0


@pytest.mark.parametrize("category,months", [("MALE", 3), ("FEMALE", 4), ("UNSPECIFIED", None)])
def test_configured_interval_and_history_estimate(api, category, months):
    row = completed(api, self_profile={"blood_group": "O-", "interval_category": category})
    assert row["interval_months_applied"] == months
    assert (row["estimated_next_date"] is not None) == (months is not None)
    assert "not medical eligibility or clearance" in row["tracking_label"]
    history = api["client"].get("/api/v1/donors/" + row["donor_profile_id"] + "/donations",
                                 headers=auth(api)).json()["items"]
    assert history[0]["id"] == row["id"]


def test_rule_changes_only_apply_to_future_recording_and_latest_is_date_sorted(api):
    from sqlalchemy import text
    early = completed(api, donation_date="2024-01-31")
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE donation_interval_rules SET interval_months=5 "
                          "WHERE interval_category='MALE'"))
    later = completed(api, donation_date="2024-02-29", self_profile=None)
    # A subsequently entered older donation must not become the latest.
    completed(api, donation_date="2023-12-31", self_profile=None)
    assert early["interval_months_applied"] == 3 and early["estimated_next_date"] == "2024-04-30"
    assert later["interval_months_applied"] == 5 and later["estimated_next_date"] == "2024-07-29"
    donor = api["client"].get("/api/v1/donors/" + early["donor_profile_id"],
                              headers=auth(api)).json()
    assert donor["last_donation_date"] == "2024-02-29" and donor["interval_months"] == 5
    assert donor["days_since_last_donation"] > 0


def test_missing_interval_rule_fails_without_partial_profile_or_donation(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE donation_interval_rules SET is_active=FALSE "
                          "WHERE interval_category='MALE'"))
    assert record(api).status_code == 503
    assert scalar(api, "SELECT COUNT(*) FROM donor_profiles") == 0
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 0


def test_revoked_record_grant_and_missing_self_profile(api):
    from sqlalchemy import text
    assert record(api, self_profile=None).status_code == 422
    with api["engine"].begin() as conn:
        conn.execute(text("""
            DELETE FROM role_permissions WHERE role_id=(SELECT id FROM roles WHERE name='Volunteer')
              AND permission_key='donation.record'
        """))
    assert record(api).status_code == 403
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 0


def test_incomplete_account_identity_fails_safely(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        conn.execute(text("""
            UPDATE people SET email='synthetic-invalid-email'
            WHERE id=(SELECT person_id FROM users WHERE id=:id)
        """), {"id": api["accounts"]["Volunteer"]["id"]})
    response = record(api)
    assert response.status_code == 422 and 'synthetic-invalid-email' not in response.text
    assert scalar(api, "SELECT COUNT(*) FROM donor_profiles") == 0


def test_goodies_does_not_cross_domain_scope(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        domain = conn.execute(text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")) \
            .scalar_one()
    row = completed(api, "Coordinator", domain_id=str(domain))
    response = api["client"].post(f'/api/v1/donations/{row["id"]}/goodies/provided',
                                  headers=auth(api, "Domain Lead"))
    assert response.status_code == 404
    assert api["client"].get("/api/v1/goodies", headers=auth(api, "Domain Lead")) \
        .json()["pending"] == 0


def test_future_duplicate_and_unauthorized_history(api):
    assert record(api, donation_date=str(organization_today() + timedelta(days=1))) \
        .status_code == 422
    retry = str(uuid4())
    row = completed(api, idempotency_key=retry)
    assert record(api, idempotency_key=retry).status_code == 409
    base = "/api/v1/donations/" + row["id"]
    # Revoke operational grants without changing hierarchy to exercise explicit permissions.
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        conn.execute(text("""
            DELETE FROM role_permissions
            WHERE role_id=(SELECT id FROM roles WHERE name='Coordinator')
              AND permission_key IN ('donor.manage','request.manage','goodies.view')
        """))
    headers = auth(api, "Coordinator")
    assert api["client"].get(base, headers=headers).status_code == 404
    assert api["client"].get(base + "/history", headers=headers).status_code == 404
    assert api["client"].get("/api/v1/donations", headers=headers).json()["items"] == []
    assert api["client"].patch(base, headers=auth(api), json={"units_donated": 2}) \
        .status_code == 405
    assert api["client"].delete(base, headers=auth(api)).status_code == 405


@pytest.mark.parametrize("role,expected", [("Domain Lead", 200), ("Coordinator", 403),
                                         ("Volunteer", 403), ("YRC Admin", 403),
                                         ("Super Admin", 403)])
def test_routine_goodies_explicit_grants(api, role, expected):
    row = completed(api)
    response = api["client"].post(f'/api/v1/donations/{row["id"]}/goodies/provided',
                                  headers=auth(api, role))
    assert response.status_code == expected
    assert scalar(api, "SELECT goodies_status FROM donations") == (
        "PROVIDED" if expected == 200 else "PENDING")


@pytest.mark.parametrize("admin", ["YRC Admin", "Super Admin"])
def test_goodies_override_preserves_original_attribution(api, admin):
    row = completed(api)
    base = f'/api/v1/donations/{row["id"]}/goodies'
    client, lead = api["client"], auth(api, "Domain Lead")
    first = client.post(base + "/provided", headers=lead)
    assert first.status_code == 200
    assert client.post(base + "/provided", headers=lead).status_code == 409
    assert client.post(base + "/override", headers=auth(api, admin),
                       json={"status": "PENDING", "version": 2, "reason": " "}).status_code == 422
    response = client.post(base + "/override", headers=auth(api, admin), json={
        "status": "PENDING", "version": 2, "reason": "Synthetic mistaken handover correction",
    })
    assert response.status_code == 200, response.text
    assert response.json()["previous_provider_id"] == str(api["accounts"]["Domain Lead"]["id"])
    assert response.json()["previous_provided_at"] == first.json()["provided_at"]
    assert response.json()["provider_id"] is None
    assert scalar(api, "SELECT COUNT(*) FROM goodies_events") == 3
    assert client.post(base + "/provided", headers=lead).status_code == 200
    assert scalar(api, "SELECT COUNT(*) FROM goodies_events") == 4


def test_goodies_queue_counts_pagination_privacy_and_override_scope(api):
    first, _ = completed(api), completed(api)
    base = f'/api/v1/donations/{first["id"]}/goodies'
    assert api["client"].post(base + "/provided", headers=auth(api, "Domain Lead")) \
        .status_code == 200
    for role in ("Volunteer", "Domain Lead", "Coordinator"):
        assert api["client"].post(base + "/override", headers=auth(api, role), json={
            "status": "PENDING", "version": 2, "reason": "Synthetic correction",
        }).status_code == 403
    assert api["client"].get("/api/v1/goodies", headers=auth(api)).status_code == 403
    response = api["client"].get("/api/v1/goodies?status=PENDING&limit=1",
                                  headers=auth(api, "Coordinator"))
    assert response.status_code == 200 and len(response.json()["items"]) == 1
    assert response.json()["pending"] == response.json()["provided"] == 1
    assert "email_snapshot" not in response.text and "phone_snapshot" not in response.text


def test_goodies_audit_failure_rolls_back_state_events(api):
    row = completed(api)
    reject_audit(api, "goodies.provided")
    assert api["client"].post(f'/api/v1/donations/{row["id"]}/goodies/provided',
                              headers=auth(api, "Domain Lead")).status_code == 409
    assert scalar(api, "SELECT goodies_status FROM donations") == "PENDING"
    assert scalar(api, "SELECT COUNT(*) FROM goodies_events") == 1


def test_goodies_override_audit_failure_preserves_prior_handover(api):
    row = completed(api)
    base = f'/api/v1/donations/{row["id"]}/goodies'
    provided = api["client"].post(base + "/provided", headers=auth(api, "Domain Lead"))
    assert provided.status_code == 200
    reject_audit(api, "goodies.override")
    response = api["client"].post(base + "/override", headers=auth(api, "YRC Admin"), json={
        "status": "PENDING", "version": 2, "reason": "Synthetic failed correction",
    })
    assert response.status_code == 409
    assert scalar(api, "SELECT goodies_status FROM donations") == "PROVIDED"
    assert scalar(api, "SELECT goodies_provided_by_user_id FROM donations") == \
        api["accounts"]["Domain Lead"]["id"]
    assert scalar(api, "SELECT COUNT(*) FROM goodies_events") == 2


def test_concurrent_distribution_only_one_commits(api):
    from yrc.core.errors import ServiceError
    from yrc.modules.access.policy import Principal
    from yrc.modules.donations.service import provide
    row = completed(api)
    actor = Principal(api["accounts"]["Domain Lead"]["id"], uuid4(), "Domain Lead",
                      frozenset({"goodies.view", "goodies.mark_provided"}),
                      frozenset({UUID(api["domain_id"])}))

    def attempt():
        try:
            provide(api["engine"], actor, UUID(row["id"]))
            return 200
        except ServiceError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: attempt(), range(2))) == [200, 409]
    assert scalar(api, "SELECT COUNT(*) FROM goodies_events WHERE event_type='PROVIDED'") == 1


def snapshot_identity(row):
    return {"full_name": row["donor_name_snapshot"], "email": row["email_snapshot"],
            "phone": row["phone_snapshot"], "is_student": row["is_student_snapshot"],
            "roll_number": row["roll_number_snapshot"], "blood_group": row["blood_group_snapshot"],
            "interval_category": row["interval_category_snapshot"]}


@pytest.mark.parametrize("association", ["standalone", "confirmed_match"])
def test_arranged_own_person_rejected_atomically(api, association):
    from donation_support import make_request, match
    own = completed(api)
    link = {}
    confirmed = None
    if association == "confirmed_match":
        request = make_request(api)
        confirmed = match(api, request, {"id": own["donor_profile_id"]}, "CONFIRMED")
        joined = api["client"].post(f'/api/v1/requests/{request["id"]}/participation',
                                     headers=auth(api), json={})
        assert joined.status_code == 201
        link = {"request_id": request["id"], "request_donor_match_id": confirmed["id"]}
    before = {table: scalar(api, f"SELECT COUNT(*) FROM {table}") for table in (
        "donations", "goodies_events", "match_activity", "donor_profiles",
    )}
    before_audit = scalar(api, "SELECT COUNT(*) FROM audit_logs WHERE "
                          "action IN ('donation.create','match.transition')")
    response = record(api, donation_type="ARRANGED", self_profile=None,
                      donor_profile_id=own["donor_profile_id"],
                      donor=snapshot_identity(own), **link)
    assert response.status_code == 422, response.text
    assert "Use SELF" in response.json()["detail"]
    for table, count in before.items():
        assert scalar(api, f"SELECT COUNT(*) FROM {table}") == count
    assert scalar(api, "SELECT COUNT(*) FROM audit_logs WHERE "
                  "action IN ('donation.create','match.transition')") == before_audit
    if confirmed:
        assert scalar(api, "SELECT match_status FROM request_donor_matches WHERE id=:id",
                      id=confirmed["id"]) == "CONFIRMED"
        assert scalar(api, "SELECT version FROM request_donor_matches WHERE id=:id",
                      id=confirmed["id"]) == confirmed["version"]


@pytest.mark.parametrize("donor_kind", ["external", "other_member"])
def test_arranged_other_person_remains_valid(api, donor_kind):
    if donor_kind == "other_member":
        other = completed(api, "Coordinator")
        changes = {"donor": snapshot_identity(other), "donor_profile_id": other["donor_profile_id"]}
    else:
        changes = {"donor": identity()}
    row = completed(api, donation_type="ARRANGED", self_profile=None, **changes)
    assert row["arranged_by_user_id"] == str(api["accounts"]["Volunteer"]["id"])
    assert row["self_donor_user_id"] is None
    assert scalar(api, """
        SELECT dp.person_id<>u.person_id FROM donations d
        JOIN donor_profiles dp ON dp.id=d.donor_profile_id
        JOIN users u ON u.id=d.arranged_by_user_id WHERE d.id=:id
    """, id=row["id"])


def test_self_cannot_select_another_existing_member_profile(api):
    other = completed(api, "Coordinator")
    response = record(api, donor_profile_id=other["donor_profile_id"])
    assert response.status_code == 422
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 1
    # No donor selection is necessary or accepted for the authenticated SELF flow.
    own = completed(api)
    assert own["self_donor_user_id"] == str(api["accounts"]["Volunteer"]["id"])


def test_arranged_own_person_without_profile_rolls_back_profile_creation(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        person = conn.execute(text("""
            UPDATE people SET phone='+919555000001'
            WHERE id=(SELECT person_id FROM users WHERE id=:user) RETURNING *
        """), {"user": api["accounts"]["Volunteer"]["id"]}).mappings().one()
    details = {k: person[k] for k in ("full_name", "email", "phone", "is_student", "roll_number")}
    details.update(blood_group="B+", interval_category="MALE")
    response = record(api, donation_type="ARRANGED", self_profile=None,
                      person_id=str(person["id"]), donor=details)
    assert response.status_code == 422 and "Use SELF" in response.json()["detail"]
    for table in ("donor_profiles", "donations", "goodies_events", "match_activity"):
        assert scalar(api, f"SELECT COUNT(*) FROM {table}") == 0
    assert scalar(api, "SELECT COUNT(*) FROM audit_logs WHERE action='donation.create'") == 0
