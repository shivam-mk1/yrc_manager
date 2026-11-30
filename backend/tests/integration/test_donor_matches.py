from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from donation_support import (
    auth,
    completed,
    create_donor,
    make_request,
    match,
    record,
    reject_audit,
    scalar,
)

pytestmark = pytest.mark.integration


def test_match_creation_attribution_duplicates_and_privacy(api):
    request = make_request(api)
    donor, data = create_donor(api)
    row = match(api, request, donor)
    assert row["arranged_by_user_id"] == str(api["accounts"]["Domain Lead"]["id"])
    assert row["required_blood_group"] == row["donor_blood_group"] == "B+"
    base, headers = f'/api/v1/requests/{request["id"]}/matches', auth(api, "Domain Lead")
    duplicate = api["client"].post(base, headers=headers, json={"donor_profile_id": donor["id"]})
    assert duplicate.status_code == 409
    assert scalar(api, "SELECT COUNT(*) FROM match_activity") == 1
    history = api["client"].get(base + "/" + row["id"] + "/history", headers=headers)
    assert history.status_code == 200 and history.json()[0]["event_type"] == "CREATED"
    assert data["phone"] not in history.text and data["email"] not in history.text
    assert "SENSITIVE SYNTHETIC" not in history.text


@pytest.mark.parametrize("old,new", [
    ("IDENTIFIED", "CONTACTED"), ("IDENTIFIED", "DECLINED"), ("IDENTIFIED", "WITHDRAWN"),
    ("CONTACTED", "CONFIRMED"), ("CONTACTED", "DECLINED"), ("CONTACTED", "WITHDRAWN"),
    ("CONFIRMED", "DECLINED"), ("CONFIRMED", "WITHDRAWN"),
])
def test_allowed_match_transitions(api, old, new):
    request, (donor, _) = make_request(api), create_donor(api)
    row = match(api, request, donor, old)
    base = f'/api/v1/requests/{request["id"]}/matches/{row["id"]}'
    response = api["client"].patch(base, headers=auth(api, "Domain Lead"),
                                   json={"status": new, "version": row["version"]})
    assert response.status_code == 200, response.text
    assert response.json()["version"] == row["version"] + 1
    assert response.json()["match_status"] == new
    assert api["client"].patch(base, headers=auth(api, "Domain Lead"),
                                json={"status": new, "version": row["version"]}).status_code == 409


@pytest.mark.parametrize("invalid", ["request", "donor", "permission", "actor_spoof"])
def test_invalid_match_creation(api, invalid):
    request, (donor, _) = make_request(api), create_donor(api)
    body = {"donor_profile_id": donor["id"]}
    if invalid == "donor":
        body["donor_profile_id"] = str(uuid4())
    if invalid == "actor_spoof":
        body["arranged_by_user_id"] = str(api["accounts"]["Volunteer"]["id"])
    request_id = str(uuid4()) if invalid == "request" else request["id"]
    role = "Volunteer" if invalid == "permission" else "Domain Lead"
    response = api["client"].post(f"/api/v1/requests/{request_id}/matches", headers=auth(api, role),
                                  json=body)
    assert response.status_code == {"request": 404, "donor": 404, "permission": 403,
                                    "actor_spoof": 422}[invalid]
    assert scalar(api, "SELECT COUNT(*) FROM match_activity") == 0


def test_invalid_terminal_and_standalone_donated_updates(api):
    request, (donor, _) = make_request(api), create_donor(api)
    row = match(api, request, donor)
    url = f'/api/v1/requests/{request["id"]}/matches/{row["id"]}'
    headers = auth(api, "Domain Lead")
    for status in ("CONFIRMED", "DONATED"):
        assert api["client"].patch(url, headers=headers,
                                   json={"status": status, "version": 1}).status_code == 422
    response = api["client"].patch(url, headers=headers, json={"status": "DECLINED", "version": 1})
    assert response.status_code == 200
    assert api["client"].patch(url, headers=headers,
                               json={"status": "CONTACTED", "version": 2}).status_code == 422


def test_cross_domain_and_revoked_permission(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        domain = conn.execute(text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")) \
            .scalar_one()
    request, (donor, _) = make_request(api, str(domain)), create_donor(api)
    url = f'/api/v1/requests/{request["id"]}/matches'
    assert api["client"].post(url, headers=auth(api, "Domain Lead"),
                              json={"donor_profile_id": donor["id"]}).status_code == 404
    assert api["client"].post(url, headers=auth(api, "Coordinator"),
                              json={"donor_profile_id": donor["id"]}).status_code == 201
    with api["engine"].begin() as conn:
        conn.execute(text("""
            DELETE FROM role_permissions
            WHERE role_id=(SELECT id FROM roles WHERE name='Coordinator')
            AND permission_key='request.matches.manage'
        """))
    assert api["client"].get(url, headers=auth(api, "Coordinator")).status_code == 403


def test_active_participation_only_opens_matched_donor_for_one_request(api):
    request, (donor, _) = make_request(api), create_donor(api)
    other, _ = create_donor(api)
    match(api, request, donor)
    headers = auth(api)
    url = "/api/v1/donors/" + donor["id"]
    assert api["client"].get(url, params={"request_id": request["id"]},
                             headers=headers).status_code == 404
    joined = api["client"].post(f'/api/v1/requests/{request["id"]}/participation',
                                 headers=headers, json={})
    assert joined.status_code == 201, joined.text
    assert api["client"].get(url, params={"request_id": request["id"]},
                             headers=headers).status_code == 200
    donation = record(api, request_id=request["id"])
    assert donation.status_code == 201, donation.text
    assert api["client"].get(url, headers=headers).status_code == 404
    assert api["client"].get("/api/v1/donors/" + other["id"],
                             params={"request_id": request["id"]},
                             headers=headers).status_code == 404
    api["client"].patch(f'/api/v1/requests/{request["id"]}/participation', headers=headers,
                         json={"status": "WITHDRAWN", "version": joined.json()["version"]})
    assert api["client"].get(url, params={"request_id": request["id"]},
                             headers=headers).status_code == 404


def test_match_completion_atomic_and_snapshot_correct(api):
    request, (donor, data) = make_request(api), create_donor(api)
    row = match(api, request, donor, "CONFIRMED")
    donation = completed(api, "Domain Lead", donation_type="ARRANGED", self_profile=None,
                         donor=data, donor_profile_id=donor["id"], request_id=request["id"],
                         request_donor_match_id=row["id"])
    assert donation["request_donor_match_id"] == row["id"]
    assert scalar(api, "SELECT match_status FROM request_donor_matches WHERE id=:id",
                  id=row["id"]) == "DONATED"
    duplicate = record(api, "Domain Lead", donation_type="ARRANGED", self_profile=None,
                       donor=data, donor_profile_id=donor["id"], request_id=request["id"],
                       request_donor_match_id=row["id"])
    assert duplicate.status_code == 409
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 1


@pytest.mark.parametrize("mismatch", ["request", "donor", "state"])
def test_match_donation_integrity_rejections(api, mismatch):
    request, (donor, data) = make_request(api), create_donor(api)
    row = match(api, request, donor, "IDENTIFIED" if mismatch == "state" else "CONFIRMED")
    request_id = make_request(api)["id"] if mismatch == "request" else request["id"]
    if mismatch == "donor":
        donor, data = create_donor(api)
    response = record(api, "Domain Lead", donation_type="ARRANGED", self_profile=None,
                      donor=data, donor_profile_id=donor["id"], request_id=request_id,
                      request_donor_match_id=row["id"])
    assert response.status_code == {"request": 404, "donor": 422, "state": 409}[mismatch]
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 0


def test_failed_completion_rolls_back_match_donation_history_audit(api):
    request, (donor, data) = make_request(api), create_donor(api)
    row = match(api, request, donor, "CONFIRMED")
    reject_audit(api, "donation.create")
    response = record(api, "Domain Lead", donation_type="ARRANGED", self_profile=None,
                      donor=data, donor_profile_id=donor["id"], request_id=request["id"],
                      request_donor_match_id=row["id"])
    assert response.status_code == 409
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 0
    assert scalar(api, "SELECT COUNT(*) FROM goodies_events") == 0
    assert scalar(api, "SELECT match_status FROM request_donor_matches WHERE id=:id",
                  id=row["id"]) == "CONFIRMED"
    assert scalar(api, "SELECT COUNT(*) FROM match_activity WHERE match_id=:id", id=row["id"]) == 3


def test_concurrent_stale_match_updates_only_one_commits(api):
    from yrc.core.errors import ServiceError
    from yrc.modules.access.policy import Principal
    from yrc.modules.donations import matching
    from yrc.modules.donations.match_contracts import MatchUpdate
    request, (donor, _) = make_request(api), create_donor(api)
    row = match(api, request, donor)
    actor = Principal(api["accounts"]["Domain Lead"]["id"], uuid4(), "Domain Lead",
                      frozenset({"request.view", "request.manage", "request.matches.manage"}),
                      frozenset({UUID(api["domain_id"])}))

    def attempt():
        try:
            matching.update(api["engine"], actor, UUID(request["id"]), UUID(row["id"]),
                            MatchUpdate(status="CONTACTED", version=1))
            return 200
        except ServiceError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: attempt(), range(2))) == [200, 409]
    assert scalar(api, "SELECT COUNT(*) FROM match_activity") == 2
