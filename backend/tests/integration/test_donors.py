from uuid import UUID, uuid4

import pytest
from donation_support import auth, completed, create_donor, identity, scalar

pytestmark = pytest.mark.integration


def test_directory_masks_contacts_and_pages_filters(api):
    first, data = create_donor(api)
    create_donor(api, identity(full_name="Other Donor", blood_group="A-"))
    token = auth(api)
    response = api["client"].get("/api/v1/donors?blood_group=B%2B&name=Synthetic&limit=1",
                                  headers=token)
    assert response.status_code == 200
    assert [r["id"] for r in response.json()["items"]] == [first["id"]]
    assert not {"email", "phone", "roll_number", "person_id"} & response.json()["items"][0].keys()
    assert data["email"] not in response.text and data["phone"] not in response.text
    assert api["client"].get("/api/v1/donors?limit=1&offset=1", headers=token).json()["items"]
    assert api["client"].get("/api/v1/donors?limit=101", headers=token).status_code == 422
    assert api["client"].get("/api/v1/donors/" + first["id"], headers=token).status_code == 404
    assert api["client"].get("/api/v1/donors/" + first["id"] + "/donations",
                             headers=token).status_code == 404
    assert api["client"].get("/api/v1/donors", params={"contact": data["email"]},
                             headers=token).status_code == 403
    found = api["client"].get("/api/v1/donors", params={"contact": data["email"]},
                             headers=auth(api, "Domain Lead"))
    assert len(found.json()["items"]) == 1


@pytest.mark.parametrize("changes", [
    {"full_name": " "}, {"email": " "}, {"phone": " "}, {"blood_group": "X+"},
    {"interval_category": "UNKNOWN"}, {"is_student": True, "roll_number": " "},
])
def test_invalid_donor_http_validation(api, changes):
    response = api["client"].post("/api/v1/donors", headers=auth(api, "Domain Lead"),
                                  json={**identity(**changes), "domain_id": api["domain_id"]})
    assert response.status_code == 422
    assert scalar(api, "SELECT COUNT(*) FROM donor_profiles") == 0


def test_student_identity_and_conflicting_phone_no_automatic_merge(api):
    donor, data = create_donor(api, identity(is_student=True, roll_number="SYNTHETIC-24001"))
    assert donor["is_student"]
    collision = identity(phone=data["phone"])
    response = api["client"].post("/api/v1/donors", headers=auth(api, "Domain Lead"),
                                  json={**collision, "domain_id": api["domain_id"]})
    assert response.status_code == 409
    assert scalar(api, "SELECT COUNT(*) FROM donor_profiles") == 1


def test_account_person_explicitly_reused(api):
    from sqlalchemy import text
    # Existing fixture accounts share a synthetic phone, so give this person a unique one.
    user = api["accounts"]["Volunteer"]
    with api["engine"].begin() as conn:
        person = conn.execute(text("""
            UPDATE people SET phone='+919999888877'
            WHERE id=(SELECT person_id FROM users WHERE id=:id)
            RETURNING *
        """), {"id": user["id"]}).mappings().one()
    data = identity(**{k: person[k] for k in ("full_name", "email", "phone", "is_student")})
    response = api["client"].post("/api/v1/donors", headers=auth(api, "Domain Lead"), json={
        **data, "domain_id": api["domain_id"], "person_id": str(person["id"]),
    })
    assert response.status_code == 201, response.text
    stored = scalar(api, "SELECT person_id FROM donor_profiles WHERE id=:id",
                    id=response.json()["id"])
    assert stored == person["id"]
    assert scalar(api, "SELECT COUNT(*) FROM people") == 5
    own = api["client"].get("/api/v1/donors/" + response.json()["id"], headers=auth(api))
    assert own.status_code == 200 and own.json()["email"] == person["email"]


def test_unauthorized_creation_update_and_scoped_details(api):
    donor, data = create_donor(api)
    client, headers = api["client"], auth(api)
    assert client.post("/api/v1/donors", headers=headers,
                       json={**identity(), "domain_id": api["domain_id"]}).status_code == 403
    assert client.patch("/api/v1/donors/" + donor["id"], headers=headers,
                        json={**data, "version": 1}).status_code == 403
    assert client.get("/api/v1/donors").status_code == 401
    assert client.get("/api/v1/donors/" + str(uuid4()),
                      headers=auth(api, "Domain Lead")).status_code == 404


def test_profile_update_preserves_snapshots_and_deactivation(api):
    data = identity()
    donation = completed(api, donation_type="ARRANGED", donor=data, self_profile=None)
    donor_id = donation["donor_profile_id"]
    token, client = auth(api, "Domain Lead"), api["client"]
    changed = {**data, "blood_group": "AB-", "interval_category": "FEMALE",
               "full_name": "Corrected Future Name", "version": 1}
    response = client.patch("/api/v1/donors/" + donor_id, headers=token, json=changed)
    assert response.status_code == 200, response.text
    original = client.get("/api/v1/donations/" + donation["id"], headers=auth(api)).json()
    assert original["donor_name_snapshot"] == data["full_name"]
    assert original["blood_group_snapshot"] == "B+" and original["interval_months_applied"] == 3
    assert client.patch("/api/v1/donors/" + donor_id, headers=token, json=changed) \
        .status_code == 409
    changed.update(version=2, is_active=False)
    assert client.patch("/api/v1/donors/" + donor_id, headers=token, json=changed) \
        .status_code == 200
    assert client.get("/api/v1/donors", headers=token).json()["items"] == []
    assert scalar(api, "SELECT COUNT(*) FROM donations") == 1


def test_contact_search_and_update_respect_domain_scope(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        domain = conn.execute(text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")) \
            .scalar_one()
    data = identity()
    response = api["client"].post("/api/v1/donors", headers=auth(api, "Coordinator"),
                                  json={**data, "domain_id": str(domain)})
    assert response.status_code == 201
    headers = auth(api, "Domain Lead")
    donor_id = response.json()["id"]
    assert api["client"].get("/api/v1/donors/" + donor_id, headers=headers).status_code == 404
    assert api["client"].get("/api/v1/donors", headers=headers,
                             params={"contact": data["phone"]}).json()["items"] == []
    assert api["client"].patch("/api/v1/donors/" + donor_id, headers=headers,
                               json={**data, "version": 1}).status_code == 404
    assert UUID(donor_id) != domain
