import hashlib
import io
from uuid import uuid4

import pytest

pytestmark = pytest.mark.integration


def headers(api, role="Volunteer"):
    response = api["client"].post("/api/v1/auth/login", json={
        "email": api["accounts"][role]["email"], "password": "test-only-passphrase",
    })
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def png():
    from PIL import Image
    output = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(output, format="PNG")
    return output.getvalue()


def upload(api, auth, data=None, name="slip.png", mime="image/png"):
    return api["client"].post("/api/v1/files/requisitions", params={"filename": name},
                              headers={**auth, "Content-Type": mime},
                              content=png() if data is None else data)


def body(api, asset, **changes):
    return {"requisition_file_id": asset["id"], "ocr_extraction_id": asset["ocr_extraction_id"],
            "domain_id": api["domain_id"], "patient_name": "Synthetic Patient",
            "required_blood_group": "B+", "component_type": "RDP", "units_required": "2.00",
            "hospital_name": "Synthetic Hospital", "attendant_phone": "+919999999999", **changes}


def test_verified_upload_private_download_and_no_implicit_request(api):
    from sqlalchemy import text
    auth, data = headers(api), png()
    response = upload(api, auth, data)
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset["sha256"] == hashlib.sha256(data).hexdigest()
    assert asset["asset_type"] == "REQUISITION_SLIP" and asset["ocr_status"] == "QUEUED"
    assert "storage_key" not in asset
    content = api["client"].get(f'/api/v1/files/{asset["id"]}/content', headers=auth)
    assert content.status_code == 200 and content.content == data
    assert content.headers["cache-control"] == "no-store"
    assert "attachment" in content.headers["content-disposition"]
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM blood_requests")).scalar_one() == 0
        stored = conn.execute(text("SELECT storage_key FROM file_assets")).scalar_one()
        assert len(stored) == 64
    assert (api["storage"].root / stored).stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("name,mime,data,status", [
    ("slip.exe", "application/octet-stream", b"MZbad", 415),
    ("slip.png", "image/jpeg", b"anything", 415),
    ("slip.png", "image/png", b"not a PNG", 422),
    ("slip.pdf", "application/pdf", b"%PDF-1.7\ncorrupt\n%%EOF", 422),
    ("../slip.png", "image/png", b"bad", 422),
    ("C:\\slip.png", "image/png", b"bad", 422),
    ("slip.png", "image/png", b"", 422),
])
def test_invalid_uploads_leave_no_assets(api, name, mime, data, status):
    from sqlalchemy import text
    response = upload(api, headers(api), data, name, mime)
    assert response.status_code == status
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM file_assets")).scalar_one() == 0
    assert not list(api["storage"].root.iterdir())


def test_valid_pdf_and_jpeg(api):
    from PIL import Image
    from public_media_support import MemoryCloudinary
    from pypdf import PdfWriter

    from yrc.modules.public_media.provider import get_public_media
    provider = MemoryCloudinary()
    api['app'].dependency_overrides[get_public_media] = lambda: provider
    auth, document = headers(api), io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(document)
    assert upload(api, auth, document.getvalue(), "slip.pdf", "application/pdf").status_code == 201
    picture = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(picture, format="JPEG")
    assert upload(api, auth, picture.getvalue(), "slip.jpg", "image/jpeg").status_code == 201


def test_active_and_encrypted_pdf_rejected(api):
    from pypdf import PdfWriter
    from pypdf.actions import JavaScript

    auth = headers(api)
    for active in (True, False):
        writer, document = PdfWriter(), io.BytesIO()
        writer.add_blank_page(width=200, height=200)
        if active:
            writer.add_open_action(JavaScript("app.alert('unsafe')"))
        else:
            writer.encrypt("test-only")
        writer.write(document)
        assert upload(api, auth, document.getvalue(), "slip.pdf", "application/pdf") \
            .status_code == 422


def test_streamed_size_enforcement(api, monkeypatch):
    from yrc.core.config import get_settings
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 1024)
    assert upload(api, headers(api), b"x" * 1025).status_code == 413
    assert not list(api["storage"].root.iterdir())


def test_storage_failure_has_no_asset_or_job(api):
    from sqlalchemy import text

    from yrc.modules.files.storage import get_storage

    class UnavailableStorage:
        backend = "local"

        def put(self, key, data, mime):
            raise OSError("test storage failure")

        def delete(self, key):
            pass

    api["app"].dependency_overrides[get_storage] = UnavailableStorage
    assert upload(api, headers(api)).status_code == 503
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM file_assets")).scalar_one() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM ocr_extractions")).scalar_one() == 0


def test_asset_and_job_rollback_removes_private_object(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        conn.connection.driver_connection.execute("""
            CREATE FUNCTION reject_ocr() RETURNS TRIGGER LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'synthetic failure' USING ERRCODE='23514'; END; $$;
            CREATE TRIGGER reject_ocr BEFORE INSERT ON ocr_extractions
            FOR EACH ROW EXECUTE FUNCTION reject_ocr();
        """, prepare=False)
    assert upload(api, headers(api)).status_code == 409
    assert not list(api["storage"].root.iterdir())
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM file_assets")).scalar_one() == 0


@pytest.mark.parametrize("role", [
    "Volunteer", "Domain Lead", "Coordinator", "YRC Admin", "Super Admin",
])
def test_each_authorized_role_can_submit_reviewed_request(api, role):
    auth = headers(api, role)
    asset = upload(api, auth).json()
    response = api["client"].post("/api/v1/requests", headers=auth, json=body(api, asset))
    assert response.status_code == 201, response.text
    request = response.json()
    assert request["status"] == "OPEN" and request["sensitive_access"] is True
    assert request["created_by_user_id"] == str(api["accounts"][role]["id"])
    history = api["client"].get(f'/api/v1/requests/{request["id"]}/history', headers=auth)
    assert history.json()["items"][0]["new_status"] == "OPEN"


@pytest.mark.parametrize("field,value", [
    ("patient_name", " "), ("hospital_name", ""), ("units_required", "0"),
    ("required_blood_group", "X"), ("component_type", "PLASMA"),
    ("required_by", "2026-11-28T12:00:00"),
    ("requisition_file_id", None),
])
def test_required_or_invalid_fields_rejected(api, field, value):
    auth = headers(api)
    asset = upload(api, auth).json()
    response = api["client"].post("/api/v1/requests", headers=auth,
                                  json=body(api, asset, **{field: value}))
    assert response.status_code == 422


def test_upload_ownership_sensitive_access_and_minimized_list(api):
    from sqlalchemy import text
    owner = headers(api, "YRC Admin")
    other = headers(api, "Volunteer")
    asset = upload(api, owner).json()
    client = api["client"]
    assert client.post("/api/v1/requests", headers=other,
                       json=body(api, asset)).status_code == 404
    assert client.get(f'/api/v1/files/{asset["id"]}/content', headers=other).status_code == 404
    assert client.get(f'/api/v1/ocr/{asset["ocr_extraction_id"]}', headers=other).status_code == 404
    response = client.post("/api/v1/requests", headers=owner, json=body(api, asset))
    assert response.status_code == 201
    request_id = response.json()["id"]
    summary = client.get("/api/v1/requests", headers=other).json()["items"][0]
    assert "patient_name" not in summary and "attendant_phone" not in summary
    details = client.get(f"/api/v1/requests/{request_id}", headers=other).json()
    assert details["sensitive_access"] is False and "patient_name" not in details
    lead = headers(api, "Domain Lead")
    assert client.get(f'/api/v1/files/{asset["id"]}/content', headers=lead).status_code == 200
    # Scope seam only: no Phase 3B participation endpoint is implemented.
    with api["engine"].begin() as conn:
        conn.execute(text("""
            INSERT INTO request_volunteers(request_id,volunteer_user_id,participation_source,
                participation_status) VALUES (:request,:user,'SELF_JOINED','WORKING')
        """), {"request": request_id, "user": api["accounts"]["Volunteer"]["id"]})
    assert client.get(f'/api/v1/files/{asset["id"]}/content', headers=other).status_code == 200


def test_duplicates_and_unrelated_ocr_are_rejected(api):
    from PIL import Image
    auth = headers(api)
    asset = upload(api, auth).json()
    assert upload(api, auth).status_code == 409
    alternate = io.BytesIO()
    Image.new("RGB", (10, 10), "black").save(alternate, format="PNG")
    second = upload(api, auth, alternate.getvalue()).json()
    client = api["client"]
    assert client.post("/api/v1/requests", headers=auth, json=body(
        api, asset, ocr_extraction_id=second["ocr_extraction_id"])).status_code == 422
    assert client.post("/api/v1/requests", headers=auth, json=body(api, asset)).status_code == 201
    assert client.post("/api/v1/requests", headers=auth, json=body(api, asset)).status_code == 409


@pytest.mark.parametrize("verified,kind", [(False, "REQUISITION_SLIP"), (True, "OTHER")])
def test_unverified_and_wrong_asset_type_are_rejected_by_api_and_database(api, verified, kind):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    auth, asset_id, job_id = headers(api), uuid4(), uuid4()
    with api["engine"].begin() as conn:
        conn.execute(text("""
            INSERT INTO file_assets(id,uploaded_by_user_id,asset_type,storage_key,original_filename,
                mime_type,size_bytes,sha256,storage_backend,verified_at)
            VALUES (:id,:user,:kind,:key,'test.png','image/png',10,:digest,'local',
                CASE WHEN :verified THEN NOW() ELSE NULL END)
        """), {"id": asset_id, "user": api["accounts"]["Volunteer"]["id"], "kind": kind,
               "key": uuid4().hex * 2, "digest": "a" * 64, "verified": verified})
        conn.execute(text("INSERT INTO ocr_extractions(id,file_asset_id) VALUES (:id,:file)"),
                     {"id": job_id, "file": asset_id})
    payload = body(api, {"id": str(asset_id), "ocr_extraction_id": str(job_id)})
    assert api["client"].post("/api/v1/requests", headers=auth, json=payload).status_code == 422
    with pytest.raises(IntegrityError), api["engine"].begin() as conn:
        conn.execute(text("""
            INSERT INTO blood_requests(created_by_user_id,domain_id,requisition_file_id,
                patient_name,required_blood_group,component_type,units_required,hospital_name)
            VALUES (:user,:domain,:file,'Synthetic Patient','B+','RDP',1,'Synthetic Hospital')
        """), {"user": api["accounts"]["Volunteer"]["id"],
               "domain": api["domain_id"], "file": asset_id})


@pytest.mark.parametrize("outcome", ["success", "partial", "failure"])
def test_durable_ocr_and_manual_review(api, outcome):
    from sqlalchemy import text

    from yrc.modules.ocr.providers import Extraction
    from yrc.modules.ocr.worker import process_one

    class FixtureProvider:
        name = "deterministic-test-only"

        def extract(self, data, mime):
            if outcome == "failure":
                raise RuntimeError("synthetic OCR error")
            fields = {"patient_name": "OCR Synthetic Patient"}
            if outcome == "success":
                fields.update(required_blood_group="O+", component_type="RDP",
                              units_required="1", hospital_name="Synthetic Hospital")
            return Extraction(fields, dict.fromkeys(fields, 0.8), "SENSITIVE RAW TEST TEXT")

    auth, client = headers(api), api["client"]
    asset = upload(api, auth).json()
    assert process_one(api["engine"], api["storage"], FixtureProvider()) is True
    assert process_one(api["engine"], api["storage"], FixtureProvider()) is False
    extraction = client.get(f'/api/v1/ocr/{asset["ocr_extraction_id"]}', headers=auth).json()
    assert extraction["processing_status"] == {
        "success": "SUCCEEDED", "partial": "PARTIAL", "failure": "FAILED",
    }[outcome]
    assert "raw_text" not in extraction and "SENSITIVE RAW" not in str(extraction)
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM blood_requests")).scalar_one() == 0
    response = client.post("/api/v1/requests", headers=auth,
                           json=body(api, asset, patient_name="Manually Confirmed Synthetic"))
    assert response.status_code == 201
    assert response.json()["patient_name"] == "Manually Confirmed Synthetic"


def test_request_and_history_rollback_together(api):
    from sqlalchemy import text
    auth = headers(api)
    asset = upload(api, auth).json()
    with api["engine"].begin() as conn:
        conn.connection.driver_connection.execute("""
            CREATE FUNCTION reject_history() RETURNS TRIGGER LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'synthetic failure' USING ERRCODE='23514'; END; $$;
            CREATE TRIGGER reject_history BEFORE INSERT ON request_status_history
            FOR EACH ROW EXECUTE FUNCTION reject_history();
        """, prepare=False)
    response = api["client"].post("/api/v1/requests", headers=auth, json=body(api, asset))
    assert response.status_code == 409
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM blood_requests")).scalar_one() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM request_status_history")).scalar_one() == 0


def test_unauthenticated_and_permission_revoked_access(api):
    from sqlalchemy import text
    client, auth = api["client"], headers(api)
    asset = upload(api, auth).json()
    assert client.get("/api/v1/requests").status_code == 401
    assert upload(api, {}).status_code == 401
    assert client.get(f'/api/v1/ocr/{asset["ocr_extraction_id"]}').status_code == 401
    with api["engine"].begin() as conn:
        conn.execute(text("""
            DELETE FROM role_permissions WHERE role_id=(SELECT id FROM roles WHERE name='Volunteer')
                AND permission_key IN ('request.create','request.view')
        """))
    assert client.post("/api/v1/requests", headers=auth, json=body(api, asset)).status_code == 403
    assert client.get("/api/v1/requests", headers=auth).status_code == 403


def test_storage_traversal_symlink_and_checksum_protection(api):
    from sqlalchemy import text
    auth = headers(api)
    asset = upload(api, auth).json()
    storage = api["storage"]
    with pytest.raises(ValueError):
        storage.get("../outside")
    with api["engine"].connect() as conn:
        key = conn.execute(text("SELECT storage_key FROM file_assets WHERE id=:id"),
                           {"id": asset["id"]}).scalar_one()
    path = storage.root / key
    path.write_bytes(b"tampered")
    client = api["client"]
    assert client.get(f'/api/v1/files/{asset["id"]}/content', headers=auth).status_code == 503
    assert client.post("/api/v1/requests", headers=auth, json=body(api, asset)).status_code == 503
    path.unlink()
    path.symlink_to(storage.root / "nonexistent")
    assert client.get(f'/api/v1/files/{asset["id"]}/content', headers=auth).status_code == 503


def test_ocr_crash_recovery_and_attempt_exhaustion(api):
    from sqlalchemy import text

    from yrc.modules.ocr.providers import DisabledProvider
    from yrc.modules.ocr.worker import process_one

    asset = upload(api, headers(api)).json()
    with api["engine"].begin() as conn:
        conn.execute(text("""
            UPDATE ocr_extractions SET processing_status='PROCESSING',attempts=1,
                lease_token=:token,lease_until=NOW()-INTERVAL '1 minute'
            WHERE id=:id
        """), {"id": asset["ocr_extraction_id"], "token": uuid4()})
    assert process_one(api["engine"], api["storage"], DisabledProvider()) is True
    with api["engine"].begin() as conn:
        row = conn.execute(text("SELECT * FROM ocr_extractions WHERE id=:id"),
                           {"id": asset["ocr_extraction_id"]}).mappings().one()
        assert row["attempts"] == 2 and row["error_message"] == "NOT_CONFIGURED"
        conn.execute(text("""
            UPDATE ocr_extractions SET processing_status='PROCESSING',attempts=3,
                lease_token=:token,lease_until=NOW()-INTERVAL '1 minute' WHERE id=:id
        """), {"id": asset["ocr_extraction_id"], "token": uuid4()})
    assert process_one(api["engine"], api["storage"], DisabledProvider()) is False
    with api["engine"].connect() as conn:
        assert conn.execute(text("SELECT error_message FROM ocr_extractions WHERE id=:id"),
                            {"id": asset["ocr_extraction_id"]}).scalar_one() == "LEASE_EXHAUSTED"


def test_lead_sensitive_scope_does_not_cross_domains(api):
    from sqlalchemy import text
    owner, lead = headers(api, "YRC Admin"), headers(api, "Domain Lead")
    asset = upload(api, owner).json()
    with api["engine"].begin() as conn:
        domain = conn.execute(text("INSERT INTO domains(name) VALUES ('Other') RETURNING id")) \
            .scalar_one()
    response = api["client"].post(
        "/api/v1/requests", headers=owner, json=body(api, asset, domain_id=str(domain))
    )
    assert response.status_code == 201
    request_id = response.json()["id"]
    assert api["client"].get(f"/api/v1/requests/{request_id}", headers=lead) \
        .json()["sensitive_access"] is False
    restricted = api["client"].get(f'/api/v1/files/{asset["id"]}/content', headers=lead)
    assert restricted.status_code == 404


def test_filters_and_pagination(api):
    auth = headers(api)
    asset = upload(api, auth).json()
    client = api["client"]
    assert client.post("/api/v1/requests", headers=auth, json=body(api, asset)).status_code == 201
    assert len(client.get("/api/v1/requests?blood_group=B%2B&status=OPEN", headers=auth)
               .json()["items"]) == 1
    assert client.get("/api/v1/requests?blood_group=O%2B", headers=auth).json()["items"] == []
    assert client.get("/api/v1/requests?offset=1", headers=auth).json()["items"] == []
    assert client.get("/api/v1/requests?limit=101", headers=auth).status_code == 422


def test_creation_permission_does_not_require_domain_membership(api):
    from sqlalchemy import text
    with api["engine"].begin() as conn:
        conn.execute(text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:user"),
                     {"user": api["accounts"]["Volunteer"]["id"]})
    auth = headers(api)
    asset = upload(api, auth).json()
    assert api["client"].post("/api/v1/requests", headers=auth,
                              json=body(api, asset)).status_code == 201
