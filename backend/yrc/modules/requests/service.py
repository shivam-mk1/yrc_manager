from uuid import UUID

from sqlalchemy import Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.files.service import read_verified
from yrc.modules.files.storage import Storage
from yrc.modules.requests.contracts import Details, RequestCreate, Summary
from yrc.modules.requests.policy import sensitive_access


def create(engine: Engine, storage: Storage, actor: Principal, data: RequestCreate) -> Details:
    if not actor.can("request.create"):
        raise ServiceError(403, "Permission denied")
    with engine.begin() as conn:
        domain_active = conn.execute(text("SELECT id FROM domains WHERE id=:id AND is_active"),
                                     {"id": data.domain_id}).scalar_one_or_none()
        # Creation belongs to every request.create holder. Domain membership scopes
        # management/sensitive access, not a member's ability to report a requirement.
        if not domain_active:
            raise ServiceError(422, "Active domain required")
        asset = conn.execute(text("SELECT * FROM file_assets WHERE id=:id FOR UPDATE"),
                             {"id": data.requisition_file_id}).mappings().first()
        if asset is None or asset["uploaded_by_user_id"] != actor.user_id:
            raise ServiceError(404, "Owned requisition not found")
        if asset["asset_type"] != "REQUISITION_SLIP" or asset["verified_at"] is None:
            raise ServiceError(422, "Verified requisition slip required")
        read_verified(storage, asset)
        extraction = conn.execute(text("""
            SELECT id FROM ocr_extractions WHERE id=:ocr AND file_asset_id=:file
        """), {"ocr": data.ocr_extraction_id, "file": asset["id"]}).scalar_one_or_none()
        if extraction is None:
            raise ServiceError(422, "OCR extraction does not belong to requisition")
        # A prepared OCR result never creates a request. All reviewed fields are explicit.
        values = data.model_dump()
        values["creator"] = actor.user_id
        row = conn.execute(text("""
            INSERT INTO blood_requests(created_by_user_id,requisition_file_id,ocr_extraction_id,
                domain_id,patient_name,required_blood_group,component_type,units_required,
                hospital_name,hospital_address,required_by,attendant_name,attendant_phone,
                additional_notes)
            VALUES (:creator,:requisition_file_id,:ocr_extraction_id,:domain_id,:patient_name,
                :required_blood_group,:component_type,:units_required,:hospital_name,
                :hospital_address,:required_by,:attendant_name,:attendant_phone,:additional_notes)
            RETURNING *
        """), values).mappings().one()
        conn.execute(text("""
            INSERT INTO request_status_history(request_id,new_status,changed_by_user_id)
            VALUES (:id,'OPEN',:user)
        """), {"id": row["id"], "user": actor.user_id})
        append_audit(conn, actor.user_id, "request.create", "blood_request", row["id"])
        values = {key: row[key] for key in Details.model_fields if key != "sensitive_access"}
        return Details(**values, sensitive_access=True)


def get_row(conn, request_id: UUID):
    row = conn.execute(text("SELECT * FROM blood_requests WHERE id=:id"),
                       {"id": request_id}).mappings().first()
    if row is None:
        raise ServiceError(404, "Request not found")
    return row


def details(engine: Engine, actor: Principal, request_id: UUID) -> Details:
    with engine.connect() as conn:
        row = get_row(conn, request_id)
        if sensitive_access(conn, actor, row):
            return Details(**{k: row[k] for k in Details.model_fields if k != "sensitive_access"},
                           sensitive_access=True)
        return Details(**Summary(**row).model_dump(), sensitive_access=False)
