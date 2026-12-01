from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import Engine, text

from yrc.core.db import get_engine
from yrc.core.errors import ServiceError
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal

router = APIRouter(prefix="/ocr", tags=["Requisition OCR"])


@router.get("/{extraction_id}")
def extraction(
    extraction_id: UUID,
    actor: Annotated[Principal, Depends(current_principal)],
    engine: Annotated[Engine, Depends(get_engine)],
):
    with engine.connect() as conn:
        row = (
            conn.execute(
                text("""
            SELECT o.id,o.file_asset_id,o.processing_status,o.extracted_fields,o.field_confidence,
                o.engine_name,o.error_message,o.processed_at,o.requisition_document_id,o.page_results
            FROM ocr_extractions o
            JOIN file_assets f ON f.id=o.file_asset_id
            WHERE o.id=:id AND f.uploaded_by_user_id=:user
        """),
                {"id": extraction_id, "user": actor.user_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ServiceError(404, "Extraction not found")
        return dict(row)
