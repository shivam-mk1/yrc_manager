from uuid import UUID

from sqlalchemy import Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.files.service import read_verified
from yrc.modules.files.storage import Storage
from yrc.modules.public_media import documents
from yrc.modules.public_media import repository as media_repo
from yrc.modules.requests.contracts import Details, RequestCreate, Summary
from yrc.modules.requests.policy import sensitive_access


def create(
    engine: Engine, storage: Storage, actor: Principal, data: RequestCreate, public_media=None
) -> Details:
    if not actor.can("request.create"):
        raise ServiceError(403, "Permission denied")
    with engine.begin() as conn:
        domain_active = conn.execute(
            text("SELECT id FROM domains WHERE id=:id AND is_active"), {"id": data.domain_id}
        ).scalar_one_or_none()
        # Creation belongs to every request.create holder. Domain membership scopes
        # management/sensitive access, not a member's ability to report a requirement.
        if not domain_active:
            raise ServiceError(422, "Active domain required")
        doc = None
        file_id = data.requisition_file_id
        if data.requisition_document_id:
            doc = media_repo.document(conn, data.requisition_document_id)
        elif file_id:
            doc = (
                conn.execute(
                    text(
                        "SELECT d.* FROM requisition_documents d "
                        "JOIN requisition_document_pages p ON p.document_id=d.id "
                        "WHERE p.page_number=1 AND p.file_asset_id=:id"
                    ),
                    {"id": file_id},
                )
                .mappings()
                .first()
            )
        if doc is not None:
            if doc["uploaded_by_user_id"] != actor.user_id:
                raise ServiceError(404, "Owned requisition not found")
            if doc["blood_request_id"]:
                raise ServiceError(409, "Requisition already assigned")
            page_assets = media_repo.ordered_assets(conn, doc["id"])
            anchor = page_assets[0]["id"] if page_assets else doc["legacy_file_id"]
            if file_id and file_id != anchor:
                raise ServiceError(422, "Document/file mismatch")
            file_id = anchor
            if doc["storage_mode"] == "PUBLIC_IMAGES":
                for page in page_assets:
                    documents.read_verified(public_media, page)
        asset = (
            conn.execute(text("SELECT * FROM file_assets WHERE id=:id FOR UPDATE"), {"id": file_id})
            .mappings()
            .first()
        )
        if asset is None or asset["uploaded_by_user_id"] != actor.user_id:
            raise ServiceError(404, "Owned requisition not found")
        if asset["asset_type"] != "REQUISITION_SLIP" or asset["verified_at"] is None:
            raise ServiceError(422, "Verified requisition slip required")
        if asset["storage_backend"] == "cloudinary":
            if doc is None:
                raise ServiceError(422, "Public requisition document required")
        else:
            read_verified(storage, asset)
        extraction = conn.execute(
            text("""
            SELECT id FROM ocr_extractions WHERE id=:ocr AND file_asset_id=:file
        """),
            {"ocr": data.ocr_extraction_id, "file": asset["id"]},
        ).scalar_one_or_none()
        if extraction is None:
            raise ServiceError(422, "OCR extraction does not belong to requisition")
        # A prepared OCR result never creates a request. All reviewed fields are explicit.
        values = data.model_dump()
        if (
            doc
            and doc["storage_mode"] == "PUBLIC_IMAGES"
            and not conn.execute(
                text("SELECT 1 FROM ocr_extractions WHERE id=:id AND requisition_document_id=:doc"),
                {"id": data.ocr_extraction_id, "doc": doc["id"]},
            ).scalar_one_or_none()
        ):
            raise ServiceError(422, "OCR document mismatch")
        values["requisition_file_id"] = file_id
        values["requisition_document_id"] = doc["id"] if doc else None
        values["creator"] = actor.user_id
        row = (
            conn.execute(
                text("""
            INSERT INTO blood_requests(created_by_user_id,requisition_file_id,ocr_extraction_id,
                requisition_document_id,
                domain_id,patient_name,required_blood_group,component_type,units_required,
                hospital_name,hospital_address,required_by,attendant_name,attendant_phone,
                additional_notes)
            VALUES (:creator,:requisition_file_id,:ocr_extraction_id,:requisition_document_id,
                :domain_id,:patient_name,
                :required_blood_group,:component_type,:units_required,:hospital_name,
                :hospital_address,:required_by,:attendant_name,:attendant_phone,:additional_notes)
            RETURNING *
        """),
                values,
            )
            .mappings()
            .one()
        )
        if doc:
            conn.execute(
                text("UPDATE requisition_documents SET blood_request_id=:request WHERE id=:id"),
                {"request": row["id"], "id": doc["id"]},
            )
        conn.execute(
            text("""
            INSERT INTO request_status_history(request_id,new_status,changed_by_user_id)
            VALUES (:id,'OPEN',:user)
        """),
            {"id": row["id"], "user": actor.user_id},
        )
        append_audit(conn, actor.user_id, "request.create", "blood_request", row["id"])
        values = {
            key: row[key]
            for key in Details.model_fields
            if key in row and key != "sensitive_access"
        }
        if doc:
            values["requisition_document"] = media_repo.response(conn, doc["id"])
        return Details(**values, sensitive_access=True)


def get_row(conn, request_id: UUID):
    row = (
        conn.execute(text("SELECT * FROM blood_requests WHERE id=:id"), {"id": request_id})
        .mappings()
        .first()
    )
    if row is None:
        raise ServiceError(404, "Request not found")
    return row


def details(engine: Engine, actor: Principal, request_id: UUID) -> Details:
    with engine.connect() as conn:
        row = get_row(conn, request_id)
        if sensitive_access(conn, actor, row):
            values = {
                k: row[k] for k in Details.model_fields if k in row and k != "sensitive_access"
            }
            if row["requisition_document_id"]:
                values["requisition_document"] = media_repo.response(
                    conn, row["requisition_document_id"]
                )
            return Details(**values, sensitive_access=True)
        return Details(**Summary(**row).model_dump(), sensitive_access=False)
