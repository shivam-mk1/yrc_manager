import hashlib
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from alembic import command
from donation_support import auth, create_donor, image_bytes, scalar
from migration_support import previous_revision
from public_media_support import MemoryCloudinary
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError

from yrc.core.errors import ServiceError
from yrc.modules.access.accounts import authority_for_user
from yrc.modules.ocr.providers import Extraction
from yrc.modules.ocr.worker import process_one
from yrc.modules.public_media import documents, donor_images
from yrc.modules.public_media.provider import get_public_media

pytestmark = pytest.mark.integration


@pytest.fixture
def public(api):
    provider = MemoryCloudinary()
    api["app"].dependency_overrides[get_public_media] = lambda: provider
    return provider


def pdf(count=2, blank=False):
    import fitz

    with fitz.open() as doc:
        for index in range(count):
            page = doc.new_page(width=180, height=250)
            if not blank:
                page.insert_text((10, 30), f"Synthetic page {index + 1}")
        return doc.tobytes()


def upload(api, data=None, filename="slip.pdf", mime="application/pdf", headers=None, path=None):
    response = api["client"].post(
        path or "/api/v1/files/requisition-documents",
        params={"filename": filename},
        headers={**(headers or auth(api)), "Content-Type": mime},
        content=pdf() if data is None else data,
    )
    return response


def request_body(api, doc, **changes):
    return {
        "requisition_document_id": doc["document_id"],
        "ocr_extraction_id": doc["ocr_extraction_id"],
        "domain_id": api["domain_id"],
        "patient_name": "Synthetic protected patient",
        "required_blood_group": "B+",
        "component_type": "RDP",
        "units_required": "2",
        "hospital_name": "Synthetic Hospital",
        **changes,
    }


def picture(api, donor, version, **changes):
    return api["client"].post(
        f"/api/v1/donors/{donor['id']}/image",
        params={"filename": changes.get("filename", "portrait.png"), "version": version},
        headers={
            **changes.get("headers", auth(api, "Domain Lead")),
            "Content-Type": changes.get("mime", "image/png"),
        },
        content=changes.get("data", image_bytes()),
    )


def actor(api, role="Volunteer"):
    with api["engine"].connect() as conn:
        return authority_for_user(conn, api["accounts"][role]["id"])


def test_public_pdf_all_pages_order_metadata_and_no_private_original(api, public):
    data = pdf()
    response = upload(api, data)
    assert response.status_code == 201, response.text
    doc = response.json()
    assert doc["page_count"] == 2 and [p["page_number"] for p in doc["pages"]] == [1, 2]
    assert doc["source_sha256"] == hashlib.sha256(data).hexdigest()
    assert doc["original_mime_type"] == "application/pdf" and doc["original_size"] == len(data)
    assert all(p["url"].startswith("https://res.cloudinary.com/") for p in doc["pages"])
    assert all(value.startswith(b"\x89PNG\r\n\x1a\n") for value in public.objects.values())
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 2
    assert scalar(api, "SELECT COUNT(*) FROM ocr_extractions") == 1
    assert scalar(api, "SELECT COUNT(*) FROM file_assets WHERE mime_type='application/pdf'") == 0
    assert list(api["storage"].root.iterdir()) == []
    assert scalar(api, "SELECT COUNT(*) FROM blood_requests") == 0
    assert not any(
        key in response.text
        for key in ("api_secret", "api_key", "cloudinary_public_id", "raw_text")
    )
    assert (
        api["client"]
        .get(f"/api/v1/files/requisition-documents/{doc['document_id']}", headers=auth(api))
        .status_code
        == 200
    )


def test_existing_upload_route_selects_public_provider_and_single_image_response(api, public):
    response = upload(
        api, image_bytes(), "slip.png", "image/png", path="/api/v1/files/requisitions"
    )
    assert response.status_code == 201, response.text
    assert response.json()["page_count"] == 1
    assert scalar(api, "SELECT storage_backend FROM file_assets") == "cloudinary"


def test_repeated_identical_blank_pdf_pages_are_not_deduplicated_or_skipped(api, public):
    response = upload(api, pdf(3, blank=True))
    assert response.status_code == 201, response.text
    assert response.json()["page_count"] == 3
    assert scalar(api, "SELECT COUNT(DISTINCT sha256) FROM file_assets") == 1
    assert scalar(api, "SELECT COUNT(*) FROM requisition_document_pages") == 3


def test_request_creation_document_links_all_pages_and_sensitive_details(api, public):
    doc = upload(api).json()
    response = api["client"].post(
        "/api/v1/requests", headers=auth(api), json=request_body(api, doc)
    )
    assert response.status_code == 201, response.text
    request = response.json()
    assert request["status"] == "OPEN" and request["requisition_document"]["page_count"] == 2
    assert request["requisition_file_id"] == doc["pages"][0]["asset_id"]
    assert scalar(api, "SELECT blood_request_id FROM requisition_documents") == UUID(request["id"])
    assert len(public.reads) >= 4
    assert (
        api["client"]
        .get("/api/v1/requests/" + request["id"], headers=auth(api))
        .json()["requisition_document"]["pages"]
        == doc["pages"]
    )
    response = api["client"].post(
        "/api/v1/requests", headers=auth(api), json=request_body(api, doc)
    )
    assert response.status_code == 409


def test_document_upload_ownership_and_cross_reference_guards(api, public):
    doc = upload(api).json()
    response = api["client"].post(
        "/api/v1/requests", headers=auth(api, "Domain Lead"), json=request_body(api, doc)
    )
    assert response.status_code == 404
    assert (
        api["client"]
        .get(
            "/api/v1/files/requisition-documents/" + doc["document_id"],
            headers=auth(api, "Domain Lead"),
        )
        .status_code
        == 404
    )
    bad = request_body(api, doc, requisition_file_id=str(uuid4()))
    assert api["client"].post("/api/v1/requests", headers=auth(api), json=bad).status_code == 422
    bad = request_body(api, doc, ocr_extraction_id=str(uuid4()))
    assert api["client"].post("/api/v1/requests", headers=auth(api), json=bad).status_code == 422


@pytest.mark.parametrize(
    "case",
    ["encrypted", "active", "invalid_signature", "extension", "empty", "huge_pixels", "oversize"],
)
def test_invalid_public_upload_never_creates_asset(api, public, case, monkeypatch):
    data, mime, name = pdf(), "application/pdf", "slip.pdf"
    if case in ("encrypted", "active"):
        import io

        from pypdf import PdfWriter
        from pypdf.actions import JavaScript

        writer = PdfWriter()
        writer.add_blank_page(180, 250)
        if case == "encrypted":
            writer.encrypt("synthetic")
        else:
            writer.add_open_action(JavaScript("app.alert('unsafe')"))
        stream = io.BytesIO()
        writer.write(stream)
        data = stream.getvalue()
    elif case == "invalid_signature":
        data = b"%PDF-invalid"
    elif case == "extension":
        name = "slip.exe"
    elif case == "empty":
        data = b""
    elif case == "huge_pixels":
        import fitz

        with fitz.open() as doc:
            doc.new_page(width=10000, height=10000)
            data = doc.tobytes()
    elif case == "oversize":
        from yrc.core.config import get_settings

        api["app"].dependency_overrides[get_settings] = lambda: get_settings().model_copy(
            update={"upload_max_bytes": 10}
        )
    response = upload(api, data, name, mime)
    assert response.status_code in (413, 415, 422), response.text
    assert public.objects == {} and scalar(api, "SELECT COUNT(*) FROM file_assets") == 0


def test_partial_provider_upload_failure_cleans_acknowledged_earlier_pages(api, public):
    public.fail_page = 2
    response = upload(api)
    assert response.status_code == 503
    assert len(public.deleted) == 1 and public.objects == {}
    assert scalar(api, "SELECT COUNT(*) FROM requisition_documents") == 0
    assert scalar(api, "SELECT COUNT(*) FROM ocr_extractions") == 0


def test_failed_cleanup_remains_visible_as_failure_with_safe_identifiers(api, public, caplog):
    public.fail_page = 2
    public.fail_delete = True
    response = upload(api)
    assert response.status_code == 503 and len(public.objects) == 1
    assert "CLEANUP_FAILED_RETAINED" in caplog.text
    assert "slip.pdf" not in caplog.text and "api_secret" not in caplog.text


def test_provider_read_failure_cleans_uploaded_page_before_db_write(api, public):
    public.fail_read = True
    assert upload(api).status_code == 503
    assert public.objects == {} and len(public.deleted) == 1
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0


def test_duplicate_source_rejected_without_duplicate_upload_or_ocr(api, public):
    data = pdf()
    assert upload(api, data).status_code == 201
    assert upload(api, data).status_code == 409
    assert len(public.uploads) == 2 and scalar(api, "SELECT COUNT(*) FROM ocr_extractions") == 1


class PageOCR:
    name = "deterministic-page-test"

    def __init__(self, fail=None, conflict=False):
        self.calls = 0
        self.fail = fail
        self.conflict = conflict

    def extract(self, data, mime):
        self.calls += 1
        if self.calls == self.fail:
            raise RuntimeError("synthetic OCR failure")
        fields = (
            {"patient_name": "Synthetic Patient", "required_blood_group": "B+"}
            if self.calls == 1
            else {
                "hospital_name": "Synthetic Hospital",
                "units_required": "2",
                "component_type": "RDP",
            }
        )
        if self.conflict and self.calls == 2:
            fields["patient_name"] = "Different Patient"
        return Extraction(fields, dict.fromkeys(fields, 0.8), f"Protected raw page {self.calls}")


def test_all_page_ocr_combines_ordered_text_fields_and_confidence(api, public):
    doc = upload(api).json()
    provider = PageOCR()
    assert process_one(api["engine"], api["storage"], provider, public)
    assert provider.calls == 2
    response = api["client"].get("/api/v1/ocr/" + doc["ocr_extraction_id"], headers=auth(api))
    result = response.json()
    assert result["processing_status"] == "SUCCEEDED" and len(result["page_results"]) == 2
    assert result["extracted_fields"]["hospital_name"] == "Synthetic Hospital"
    raw = scalar(api, "SELECT raw_text FROM ocr_extractions")
    assert (
        raw.index("--- PAGE 1 ---")
        < raw.index("Protected raw page 1")
        < raw.index("--- PAGE 2 ---")
    )
    assert "Protected raw" not in response.text


@pytest.mark.parametrize("fail", [1, 2])
def test_partial_page_ocr_failure_still_processes_every_page_and_allows_manual_entry(
    api, public, fail
):
    doc = upload(api).json()
    provider = PageOCR(fail=fail)
    assert process_one(api["engine"], api["storage"], provider, public)
    assert (
        provider.calls == 2
        and scalar(api, "SELECT processing_status FROM ocr_extractions") == "PARTIAL"
    )
    response = api["client"].post(
        "/api/v1/requests", headers=auth(api), json=request_body(api, doc)
    )
    assert response.status_code == 201, response.text


def test_conflicting_ocr_values_require_review_instead_of_first_page_wins(api, public):
    upload(api)
    assert process_one(api["engine"], api["storage"], PageOCR(conflict=True), public)
    assert scalar(api, "SELECT processing_status FROM ocr_extractions") == "PARTIAL"
    assert not scalar(api, "SELECT extracted_fields ? 'patient_name' FROM ocr_extractions")


def test_public_image_retrieval_uses_hash_check_and_still_scopes_api(api, public):
    doc = upload(api).json()
    first = doc["pages"][0]
    url = f"/api/v1/files/{first['asset_id']}/content"
    assert api["client"].get(url, headers=auth(api)).status_code == 200
    assert api["client"].get(url, headers=auth(api, "Domain Lead")).status_code == 404
    public.objects[public.uploads[0]] = b"corrupt"
    assert api["client"].get(url, headers=auth(api)).status_code == 503
    assert (
        api["client"]
        .post("/api/v1/requests", headers=auth(api), json=request_body(api, doc))
        .status_code
        == 503
    )


def test_donor_image_upload_detail_and_safe_replacement(api, public):
    donor, _ = create_donor(api)
    response = picture(api, donor, 1)
    assert response.status_code == 201, response.text
    first = response.json()
    first_id = public.uploads[0]
    detail = (
        api["client"].get("/api/v1/donors/" + donor["id"], headers=auth(api, "Domain Lead")).json()
    )
    assert (
        detail["image_url"] == first["image_url"] and detail["image_asset_id"] == first["asset_id"]
    )
    response = picture(api, donor, first["version"])
    assert response.status_code == 201, response.text
    assert first_id in public.deleted and public.uploads[1] in public.objects
    assert scalar(api, "SELECT COUNT(*) FROM donor_image_history") == 2
    assert scalar(api, "SELECT COUNT(*) FROM public_media_deletions WHERE status='DELETED'") == 1
    assert scalar(api, "SELECT COUNT(*) FROM ocr_extractions") == 0


def test_unauthorized_stale_and_cross_domain_donor_image_uploads(api, public):
    donor, _ = create_donor(api)
    assert picture(api, donor, 1, headers=auth(api)).status_code == 403
    assert picture(api, donor, 99).status_code == 409
    with api["engine"].begin() as conn:
        conn.execute(
            text("UPDATE user_domains SET is_active=FALSE WHERE user_id=:id"),
            {"id": api["accounts"]["Domain Lead"]["id"]},
        )
    assert picture(api, donor, 1).status_code == 404
    assert public.objects == {}


def test_donor_image_bad_type_and_malformed_image_rejected(api, public):
    donor, _ = create_donor(api)
    assert picture(api, donor, 1, data=b"bad").status_code == 422
    assert (
        picture(api, donor, 1, data=pdf(), filename="image.pdf", mime="application/pdf").status_code
        == 415
    )
    assert scalar(api, "SELECT image_file_id FROM donor_profiles") is None


def test_simultaneous_donor_replacements_only_one_version_succeeds(api, public):
    donor, _ = create_donor(api)
    headers = auth(api, "Domain Lead")
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(
            pool.map(lambda _: picture(api, donor, 1, headers=headers).status_code, range(2))
        )
    assert sorted(result) == [201, 409]
    assert scalar(api, "SELECT COUNT(*) FROM donor_image_history") == 1
    assert len(public.objects) == 1


def test_replaced_image_deletion_failure_is_durable_and_retryable(api, public):
    donor, _ = create_donor(api)
    first = picture(api, donor, 1).json()
    public.fail_delete = True
    response = picture(api, donor, first["version"])
    assert response.status_code == 201 and len(public.objects) == 2
    assert scalar(api, "SELECT status FROM public_media_deletions") == "PENDING"
    public.fail_delete = False
    assert donor_images.process_deletion(api["engine"], public)
    assert (
        len(public.objects) == 1
        and scalar(api, "SELECT status FROM public_media_deletions") == "DELETED"
    )


class AmbiguousTransaction:
    """The server transaction outlives a failed commit ACK;not a mocked final result."""

    def __init__(self, engine, mode="before_visibility"):
        self.engine = engine
        self.connection = engine.connect()
        self.tx = self.connection.begin()
        self.connects = 0
        self.mode = mode
        self.commit_attempted = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def connect(self):
        self.connects += 1
        return self if self.connects == 2 else self.engine.connect()

    def begin(self):
        return self

    def execute(self, *args, **kwargs):
        return self.connection.execute(*args, **kwargs)

    @property
    def is_active(self):
        return self.tx.is_active

    @property
    def invalidated(self):
        return self.connection.invalidated

    def in_transaction(self):
        return self.connection.in_transaction()

    def commit(self):
        self.commit_attempted = True
        if self.mode == "after_commit":
            self.tx.commit()
        raise OperationalError("COMMIT", {}, OSError("Synthetic lost acknowledgement"))

    def rollback(self):
        if self.mode == "rollback_ack_lost":
            self.tx.rollback()
            raise OperationalError(
                "ROLLBACK", {}, OSError("Synthetic rollback acknowledgement lost")
            )
        self.tx.rollback()

    def close(self):
        pass  # The server can still finish the original transaction.

    def finish(self):
        if self.tx.is_active:
            self.tx.rollback()
        self.connection.close()


@pytest.mark.parametrize("mode", ["before_visibility", "after_commit"])
def test_public_document_uncertain_commit_retains_all_pages_then_late_commit_succeeds(
    api, public, mode
):
    from yrc.core.config import get_settings

    fault = AmbiguousTransaction(api["engine"], mode)
    try:
        with pytest.raises(OperationalError):
            documents.upload(
                fault, public, actor(api), pdf(), "slip.pdf", "application/pdf", get_settings()
            )
        assert fault.commit_attempted and len(public.objects) == 2 and public.deleted == []
        assert scalar(api, "SELECT COUNT(*) FROM requisition_documents") == (
            0 if mode == "before_visibility" else 1
        )
        if mode == "before_visibility":
            fault.tx.commit()
        with api["engine"].connect() as conn:
            rows = conn.execute(text("SELECT * FROM file_assets")).mappings().all()
            assert len(rows) == 2
            for row in rows:
                data = documents.read_verified(public, row)
                assert hashlib.sha256(data).hexdigest() == row["sha256"]
    finally:
        fault.finish()


def test_donor_replacement_uncertain_commit_never_deletes_old_or_committed_new_image(api, public):
    from yrc.core.config import get_settings

    donor, _ = create_donor(api)
    first = picture(api, donor, 1).json()
    fault = AmbiguousTransaction(api["engine"])
    try:
        with pytest.raises(OperationalError):
            donor_images.upload(
                fault,
                public,
                actor(api, "Domain Lead"),
                UUID(donor["id"]),
                first["version"],
                image_bytes(),
                "donor.png",
                "image/png",
                get_settings().public_image_max_bytes,
            )
        assert len(public.objects) == 2 and public.deleted == []
        assert scalar(api, "SELECT image_file_id FROM donor_profiles") == UUID(first["asset_id"])
        fault.tx.commit()
        assert scalar(api, "SELECT image_file_id FROM donor_profiles") != UUID(first["asset_id"])
        assert len(public.objects) == 2
        assert donor_images.process_deletion(api["engine"], public)
        assert len(public.objects) == 1
        with api["engine"].connect() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT f.* FROM file_assets f JOIN donor_profiles d "
                        "ON d.image_file_id=f.id"
                    )
                )
                .mappings()
                .one()
            )
            assert documents.read_verified(public, row).startswith(b"\x89PNG")
    finally:
        fault.finish()


def reject_public_audit(api, action):
    with api["engine"].begin() as conn:
        conn.execute(
            text(
                """CREATE FUNCTION reject_public_audit() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN IF NEW.action=:action THEN RAISE EXCEPTION 'synthetic failure'; END IF;
            RETURN NEW; END $$""".replace(":action", "'" + action + "'")
            )
        )
        conn.execute(
            text(
                "CREATE TRIGGER reject_public_audit BEFORE INSERT ON audit_logs "
                "FOR EACH ROW EXECUTE FUNCTION reject_public_audit()"
            )
        )


def test_confirmed_document_rollback_cleans_pages_and_preserves_no_metadata(api, public):
    reject_public_audit(api, "files.public_upload")
    with pytest.raises(DBAPIError):
        upload(api)
    assert public.objects == {} and len(public.deleted) == 2
    assert scalar(api, "SELECT COUNT(*) FROM requisition_documents") == 0
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
    assert scalar(api, "SELECT COUNT(*) FROM ocr_extractions") == 0


def test_confirmed_donor_replacement_rollback_keeps_previous_image_and_history(api, public):
    donor, _ = create_donor(api)
    first = picture(api, donor, 1).json()
    reject_public_audit(api, "donor.image_update")
    with pytest.raises(DBAPIError):
        picture(api, donor, first["version"])
    assert len(public.objects) == 1
    assert scalar(api, "SELECT image_file_id FROM donor_profiles") == UUID(first["asset_id"])
    assert scalar(api, "SELECT COUNT(*) FROM donor_image_history") == 1
    assert scalar(api, "SELECT COUNT(*) FROM public_media_deletions") == 0


def test_lost_rollback_ack_retains_public_orphans_conservatively(api, public):
    from yrc.core.config import get_settings

    reject_public_audit(api, "files.public_upload")
    fault = AmbiguousTransaction(api["engine"], "rollback_ack_lost")
    try:
        with pytest.raises(DBAPIError):
            documents.upload(
                fault, public, actor(api), pdf(), "slip.pdf", "application/pdf", get_settings()
            )
        assert not fault.commit_attempted and len(public.objects) == 2 and public.deleted == []
        assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
    finally:
        fault.finish()


def test_sql_pages_are_complete_and_history_is_immutable(api, public):
    doc = upload(api).json()
    for sql in (
        "UPDATE requisition_document_pages SET page_number=page_number",
        "DELETE FROM requisition_document_pages",
        "TRUNCATE requisition_document_pages",
        "UPDATE requisition_documents SET page_count=1",
        "DELETE FROM requisition_documents",
    ):
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(sql))
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(
            text(
                "INSERT INTO requisition_documents(uploaded_by_user_id,original_filename,"
                "original_mime_type,original_size,source_sha256,page_count,storage_mode) "
                "VALUES (:user,'slip.pdf','application/pdf',1,:sha,2,'PUBLIC_IMAGES')"
            ),
            {"user": api["accounts"]["Volunteer"]["id"], "sha": "a" * 64},
        )
    assert doc["page_count"] == 2


def test_donor_image_history_and_retired_assets_cannot_be_reused(api, public):
    donor, _ = create_donor(api)
    first = picture(api, donor, 1).json()
    assert picture(api, donor, first["version"]).status_code == 201
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        conn.execute(text("UPDATE donor_profiles SET image_file_id=:id"), {"id": first["asset_id"]})
    for sql in (
        "DELETE FROM donor_image_history",
        "UPDATE donor_image_history SET profile_version=1",
        "TRUNCATE donor_image_history",
    ):
        with pytest.raises(DBAPIError), api["engine"].begin() as conn:
            conn.execute(text(sql))


def test_other_private_asset_types_cannot_be_published_as_public_images(api, public):
    upload(api, image_bytes(), "slip.png", "image/png")
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        # A new raw row,not only the existing immutable metadata trigger.
        conn.execute(
            text("""INSERT INTO file_assets(uploaded_by_user_id,asset_type,storage_key,
          original_filename,mime_type,size_bytes,sha256,storage_backend,verified_at,
          cloudinary_public_id,secure_url,image_width,image_height)
          VALUES (:user,'DONATION_PHOTO',:key,'photo.png','image/png',1,:sha,'cloudinary',NOW(),
           :public,:url,1,1)"""),
            {
                "user": api["accounts"]["Volunteer"]["id"],
                "key": uuid4().hex,
                "sha": "a" * 64,
                "public": "yrc/donor-images/" + "b" * 64,
                "url": "https://res.cloudinary.com/synthetic/image/upload/v1/yrc/donor-images/"
                + "b" * 64
                + ".png",
            },
        )


@pytest.mark.parametrize("source_revision", ["0006", "0013"])
def test_legacy_upgrade_preserves_private_requisition_image_and_pdf_links(api, source_revision):
    from yrc.cli import create_member
    from yrc.modules.access.policy import Principal
    from yrc.modules.files.service import upload as private_upload

    with previous_revision(api, source_revision) as (engine, cfg):
        with engine.begin() as conn:
            user = create_member(
                conn,
                name="Legacy member",
                email="legacy.media@example.org",
                phone="+910000000009",
                role="Volunteer",
                password="synthetic-password",
            )
            domain = conn.execute(text("SELECT id FROM domains LIMIT 1")).scalar_one()
        principal = Principal(
            user, uuid4(), "Volunteer", frozenset({"request.create"}), frozenset({domain})
        )
        for content, name, mime in (
            (image_bytes(), "slip.png", "image/png"),
            (pdf(), "slip.pdf", "application/pdf"),
        ):
            asset = private_upload(
                engine, api["storage"], principal, content, name, mime, 10 * 1024 * 1024
            )
            with engine.begin() as conn:
                conn.execute(
                    text("""INSERT INTO blood_requests(created_by_user_id,requisition_file_id,
                    ocr_extraction_id,domain_id,patient_name,required_blood_group,component_type,
                    units_required,hospital_name) VALUES (:user,:file,:ocr,:domain,'Legacy patient',
                    'B+','RDP',1,'Legacy hospital')"""),
                    {
                        "user": user,
                        "file": asset["id"],
                        "ocr": asset["ocr_extraction_id"],
                        "domain": domain,
                    },
                )
        with engine.begin() as conn:
            before = conn.execute(
                text(
                    "SELECT id,requisition_file_id,created_at,updated_at "
                    "FROM blood_requests ORDER BY id"
                )
            ).all()
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            assert (
                conn.execute(
                    text(
                        "SELECT id,requisition_file_id,created_at,updated_at "
                        "FROM blood_requests ORDER BY id"
                    )
                ).all()
                == before
            )
            rows = (
                conn.execute(
                    text("SELECT * FROM requisition_documents ORDER BY original_mime_type")
                )
                .mappings()
                .all()
            )
            assert len(rows) == 2 and all(r["storage_mode"] == "LEGACY_PRIVATE" for r in rows)
            assert (
                rows[0]["original_mime_type"] == "application/pdf" and rows[0]["page_count"] is None
            )
            assert (
                conn.execute(text("SELECT COUNT(*) FROM requisition_document_pages")).scalar_one()
                == 1
            )
            assert (
                conn.execute(
                    text("SELECT COUNT(*) FROM file_assets WHERE storage_backend='cloudinary'")
                ).scalar_one()
                == 0
            )


def test_public_provider_disabled_rejects_explicit_document_endpoint(api):
    response = upload(api)
    assert response.status_code == 503
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0


def test_public_openapi_and_authorization(api, public):
    response = api["client"].post(
        "/api/v1/files/requisition-documents",
        params={"filename": "slip.png"},
        headers={"Content-Type": "image/png"},
        content=image_bytes(),
    )
    assert response.status_code == 401
    paths = api["client"].get("/api/openapi.json").json()["paths"]
    assert paths["/api/v1/files/requisition-documents"]["post"]["responses"]["201"]
    assert paths["/api/v1/donors/{donor_id}/image"]["post"]["requestBody"]["content"]["image/png"]
    assert (
        "application/pdf"
        not in paths["/api/v1/donors/{donor_id}/image"]["post"]["requestBody"]["content"]
    )


def test_failed_render_after_uploaded_page_cleans_pages_and_preserves_no_document(
    api, public, monkeypatch
):
    from yrc.modules.public_media import documents as module

    def fail_render(*args):
        yield image_bytes()
        raise ServiceError(422, "Synthetic page2 rendering failure")

    monkeypatch.setattr(module, "pages", fail_render)
    response = upload(api)
    assert response.status_code == 422 and len(public.deleted) == 1 and public.objects == {}
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0


def test_donation_evidence_stays_private_when_public_provider_enabled(api, public):
    from donation_support import completed

    donation = completed(api)
    response = api["client"].post(
        f"/api/v1/donations/{donation['id']}/photo?filename=proof.png",
        headers={**auth(api), "Content-Type": "image/png"},
        content=image_bytes(),
    )
    assert response.status_code == 201, response.text
    assert public.uploads == []
    assert (
        scalar(api, "SELECT storage_backend FROM file_assets WHERE asset_type='DONATION_PHOTO'")
        == "local"
    )


def test_private_legacy_upload_commit_uncertainty_also_retains_readable_file(api):
    from yrc.modules.files import service

    fault = AmbiguousTransaction(api["engine"])
    fault.connects = 1  # Legacy uploader has no preliminary database read.
    data = image_bytes()
    try:
        with pytest.raises(OperationalError):
            service.upload(
                fault, api["storage"], actor(api), data, "legacy.png", "image/png", 10 * 1024 * 1024
            )
        assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0
        assert len(list(api["storage"].root.iterdir())) == 1
        fault.tx.commit()
        with api["engine"].connect() as conn:
            row = conn.execute(text("SELECT * FROM file_assets")).mappings().one()
            assert service.read_verified(api["storage"], row) == data
    finally:
        fault.finish()


def test_direct_jpeg_public_upload_preserves_original_bytes_and_type(api, public):
    response = upload(api, image_bytes("JPEG"), "slip.jpg", "image/jpeg")
    assert response.status_code == 201, response.text
    assert (
        response.json()["original_mime_type"] == "image/jpeg" and response.json()["page_count"] == 1
    )
    assert scalar(api, "SELECT mime_type FROM file_assets") == "image/jpeg"


def test_public_image_axis_dimension_limit_is_enforced_before_upload(api, public):
    donor, _ = create_donor(api)
    assert picture(api, donor, 1, data=image_bytes(dimensions=(10001, 1))).status_code == 422
    assert public.objects == {}


def test_donor_replacement_deletes_old_only_after_commit_observable_from_separate_connection(
    api, public, monkeypatch
):
    donor, _ = create_donor(api)
    first = picture(api, donor, 1).json()
    original = public.delete
    observed = []

    def check_committed(public_id):
        current = scalar(api, "SELECT image_file_id FROM donor_profiles")
        observed.append(current)
        assert current != UUID(first["asset_id"])
        original(public_id)

    monkeypatch.setattr(public, "delete", check_committed)
    second = picture(api, donor, first["version"])
    assert second.status_code == 201 and observed == [UUID(second.json()["asset_id"])]


@pytest.mark.parametrize(
    "role", ["Volunteer", "Domain Lead", "Coordinator", "YRC Admin", "Super Admin"]
)
def test_all_explicit_request_creators_can_submit_public_documents(api, public, role):
    headers = auth(api, role)
    response = upload(api, headers=headers)
    assert response.status_code == 201, response.text
    document = response.json()
    response = api["client"].post(
        "/api/v1/requests", headers=headers, json=request_body(api, document)
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "OPEN"
    assert response.json()["created_by_user_id"] == str(api["accounts"][role]["id"])


def test_sql_donor_image_change_requires_attributed_history(api, public):
    from yrc.modules.public_media import repository as repo
    from yrc.modules.public_media import safety

    donor, _ = create_donor(api)
    receipts = []
    metadata = safety.verified_upload(
        public, image_bytes(), "yrc/donor-images", 10 * 1024 * 1024, receipts, uuid4()
    )
    with pytest.raises(DBAPIError), api["engine"].begin() as conn:
        asset = repo.insert_asset(
            conn, api["accounts"]["Domain Lead"]["id"], metadata, "DONOR_IMAGE", "donor.png"
        )
        conn.execute(
            text("UPDATE donor_profiles SET image_file_id=:asset WHERE id=:donor"),
            {"asset": asset["id"], "donor": donor["id"]},
        )
    assert scalar(api, "SELECT image_file_id FROM donor_profiles") is None
    assert scalar(api, "SELECT COUNT(*) FROM donor_image_history") == 0


def test_rendered_page_limit_is_enforced_before_any_external_upload(api, public):
    from yrc.core.config import get_settings

    api["app"].dependency_overrides[get_settings] = lambda: get_settings().model_copy(
        update={"public_image_max_bytes": 1024}
    )
    response = upload(api)
    assert response.status_code == 413, response.text
    assert public.uploads == []
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0


@pytest.mark.parametrize(
    "setting,value",
    [
        ("requisition_pdf_max_pages", 1),
        ("public_image_max_pixels", 100000),
        ("public_image_max_dimension", 400),
    ],
)
def test_configured_pdf_resource_limits_reject_before_provider_upload(api, public, setting, value):
    from yrc.core.config import get_settings

    api["app"].dependency_overrides[get_settings] = lambda: get_settings().model_copy(
        update={setting: value}
    )
    response = upload(api)
    assert response.status_code in (413, 422), response.text
    assert public.uploads == []
    assert scalar(api, "SELECT COUNT(*) FROM requisition_documents") == 0


def test_configured_pdf_dpi_controls_actual_uploaded_page_dimensions(api, public):
    from yrc.core.config import get_settings

    api["app"].dependency_overrides[get_settings] = lambda: get_settings().model_copy(
        update={"requisition_render_dpi": 144}
    )
    response = upload(api, pdf(1))
    assert response.status_code == 201, response.text
    assert scalar(api, "SELECT image_width FROM file_assets") == 360
    assert scalar(api, "SELECT image_height FROM file_assets") == 500


@pytest.mark.parametrize(
    "setting,value", [("public_image_max_pixels", 32), ("public_image_max_dimension", 4)]
)
def test_configured_donor_image_pixel_and_dimension_limits(api, public, setting, value):
    from yrc.core.config import get_settings

    donor, _ = create_donor(api)
    api["app"].dependency_overrides[get_settings] = lambda: get_settings().model_copy(
        update={setting: value}
    )
    assert picture(api, donor, 1).status_code == 422
    assert public.uploads == [] and scalar(api, "SELECT image_file_id FROM donor_profiles") is None


def test_direct_jpeg_request_and_donor_images_preserve_original_hash_size_and_bytes(api, public):
    source = image_bytes("JPEG")
    response = upload(api, source, "slip.jpg", "image/jpeg")
    assert response.status_code == 201, response.text
    document = response.json()
    assert next(iter(public.objects.values())) == source
    with api["engine"].connect() as conn:
        asset = (
            conn.execute(
                text("SELECT * FROM file_assets WHERE id=:id"),
                {"id": document["pages"][0]["asset_id"]},
            )
            .mappings()
            .one()
        )
        assert (
            asset["mime_type"] == "image/jpeg"
            and asset["sha256"] == hashlib.sha256(source).hexdigest()
        )
        assert asset["size_bytes"] == len(source) and asset["secure_url"].endswith(".jpg")
    created = api["client"].post(
        "/api/v1/requests", headers=auth(api), json=request_body(api, document)
    )
    assert created.status_code == 201, created.text
    donor, _ = create_donor(api)
    response = picture(api, donor, 1, data=source, mime="image/jpeg", filename="portrait.jpg")
    assert response.status_code == 201, response.text
    with api["engine"].connect() as conn:
        asset = (
            conn.execute(
                text("SELECT f.* FROM file_assets f JOIN donor_profiles d ON d.image_file_id=f.id")
            )
            .mappings()
            .one()
        )
        assert (
            asset["mime_type"] == "image/jpeg"
            and asset["sha256"] == hashlib.sha256(source).hexdigest()
        )
        assert asset["size_bytes"] == len(source)
        assert public.objects[asset["cloudinary_public_id"]] == source


def test_upgrade_0014_preserves_existing_public_png_documents_and_adds_original_jpeg(api, public):
    from yrc.cli import create_member
    from yrc.core.config import get_settings
    from yrc.modules.access.policy import Principal

    with previous_revision(api, "0014") as (engine, cfg):
        with engine.begin() as conn:
            user = create_member(
                conn,
                name="Prior PNG uploader",
                email="prior.png@example.org",
                phone="+910000000008",
                role="Volunteer",
                password="synthetic-password",
            )
            domain = conn.execute(text("SELECT id FROM domains LIMIT 1")).scalar_one()
        owner = Principal(
            user, uuid4(), "Volunteer", frozenset({"request.create"}), frozenset({domain})
        )
        first = documents.upload(
            engine, public, owner, image_bytes(), "prior.png", "image/png", get_settings()
        )
        with engine.begin() as conn:
            before = (
                conn.execute(text("SELECT to_jsonb(f) FROM file_assets f ORDER BY id"))
                .scalars()
                .all()
            )
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            assert (
                conn.execute(text("SELECT to_jsonb(f) FROM file_assets f ORDER BY id"))
                .scalars()
                .all()
                == before
            )
            assert (
                conn.execute(
                    text("SELECT page_count FROM requisition_documents WHERE id=:id"),
                    {"id": first.document_id},
                ).scalar_one()
                == 1
            )
        source = image_bytes("JPEG")
        second = documents.upload(
            engine, public, owner, source, "original.jpg", "image/jpeg", get_settings()
        )
        with engine.connect() as conn:
            row = (
                conn.execute(text("SELECT * FROM file_assets WHERE id=:id"), {"id": second.id})
                .mappings()
                .one()
            )
            assert (
                row["mime_type"] == "image/jpeg"
                and row["sha256"] == hashlib.sha256(source).hexdigest()
            )


def test_new_pdf_cannot_fall_back_to_original_private_storage_when_cloudinary_disabled(api):
    response = upload(api, path="/api/v1/files/requisitions")
    assert response.status_code == 503
    assert list(api["storage"].root.iterdir()) == []
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 0


def test_legacy_pdf_is_preserved_for_migration_but_not_delivered_through_http(api):
    from yrc.modules.files.service import upload as legacy_import

    source = pdf(1)
    asset = legacy_import(
        api["engine"],
        api["storage"],
        actor(api),
        source,
        "legacy.pdf",
        "application/pdf",
        10 * 1024 * 1024,
    )
    response = api["client"].get(f"/api/v1/files/{asset['id']}/content", headers=auth(api))
    assert response.status_code == 409
    key = scalar(api, "SELECT storage_key FROM file_assets WHERE id=:id", id=asset["id"])
    assert api["storage"].get(key) == source
    assert scalar(api, "SELECT COUNT(*) FROM file_assets") == 1
