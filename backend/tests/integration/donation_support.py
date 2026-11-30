"""Synthetic data and real HTTP/SQL helpers; no database replacements."""
import io
from datetime import timedelta
from uuid import uuid4

from yrc.modules.donors.intervals import organization_today


def auth(api, role="Volunteer"):
    response = api["client"].post("/api/v1/auth/login", json={
        "email": api["accounts"][role]["email"], "password": "test-only-passphrase",
    })
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def identity(**changes):
    token = uuid4()
    return {"full_name": "Synthetic Donor", "email": f"{token.hex}@example.org",
            "phone": "+91" + str(token.int % 10**10).zfill(10), "is_student": False,
            "blood_group": "B+", "interval_category": "MALE", **changes}


def create_donor(api, body=None, role="Domain Lead"):
    data = body or identity()
    response = api["client"].post("/api/v1/donors", headers=auth(api, role),
                                  json={**data, "domain_id": api["domain_id"]})
    assert response.status_code == 201, response.text
    return response.json(), data


def record(api, role="Volunteer", **changes):
    payload = {"donation_type": "SELF", "idempotency_key": str(uuid4()),
               "domain_id": api["domain_id"], "units_donated": "1",
               "donation_date": str(organization_today() - timedelta(days=1)),
               "self_profile": {"blood_group": "B+", "interval_category": "MALE"}, **changes}
    return api["client"].post("/api/v1/donations", headers=auth(api, role), json=payload)


def completed(api, role="Volunteer", **changes):
    response = record(api, role, **changes)
    assert response.status_code == 201, response.text
    return response.json()


def image_bytes(format="PNG", dimensions=(8, 8)):
    from PIL import Image
    output = io.BytesIO()
    Image.new("RGB", dimensions, "white").save(output, format=format)
    return output.getvalue()


def make_request(api, domain=None):
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    output, info = io.BytesIO(), PngInfo()
    info.add_text("synthetic", uuid4().hex)
    Image.new("RGB", (8, 8), "white").save(output, format="PNG", pnginfo=info)
    headers = auth(api, "YRC Admin")
    uploaded = api["client"].post("/api/v1/files/requisitions?filename=slip.png",
                                  headers={**headers, "Content-Type": "image/png"},
                                  content=output.getvalue())
    assert uploaded.status_code == 201, uploaded.text
    response = api["client"].post("/api/v1/requests", headers=headers, json={
        "requisition_file_id": uploaded.json()["id"],
        "ocr_extraction_id": uploaded.json()["ocr_extraction_id"],
        "domain_id": domain or api["domain_id"], "patient_name": "SENSITIVE SYNTHETIC PATIENT",
        "required_blood_group": "B+", "component_type": "RDP", "units_required": "2",
        "hospital_name": "Synthetic Hospital", "attendant_phone": "+919876543210",
    })
    assert response.status_code == 201, response.text
    return response.json()


def match(api, request, donor, status="IDENTIFIED"):
    headers = auth(api, "Domain Lead")
    base = f'/api/v1/requests/{request["id"]}/matches'
    response = api["client"].post(base, headers=headers,
                                  json={"donor_profile_id": donor["id"]})
    assert response.status_code == 201, response.text
    row = response.json()
    for next_status in ["CONTACTED", "CONFIRMED"]:
        if row["match_status"] == status:
            break
        response = api["client"].patch(base + "/" + row["id"], headers=headers,
                                       json={"status": next_status, "version": row["version"]})
        assert response.status_code == 200, response.text
        row = response.json()
    return row


def scalar(api, sql, **params):
    from sqlalchemy import text
    with api["engine"].connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def reject_audit(api, action):
    # A real SQL failure exercises rollback across business, event and audit writes.
    from sqlalchemy import text
    assert action in {"goodies.provided", "donation.create", "donation.photo.attach",
                      "match.transition", "donor.create", "goodies.override"}
    with api["engine"].begin() as conn:
        conn.execute(text(f"""
            CREATE FUNCTION reject_test_audit() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
              IF NEW.action='{action}' THEN
                RAISE EXCEPTION 'Synthetic audit rejection' USING ERRCODE='23514';
              END IF; RETURN NEW; END; $$
        """))
        conn.execute(text("""
            CREATE TRIGGER reject_test_audit BEFORE INSERT ON audit_logs
              FOR EACH ROW EXECUTE FUNCTION reject_test_audit()
        """))
