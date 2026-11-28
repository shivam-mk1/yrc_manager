"""Durable SQL worker: python -m yrc.modules.ocr.worker [--once]."""
import argparse
import json
import math
import time
from typing import Annotated
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Engine, text

from yrc.core.config import get_settings
from yrc.core.db import get_engine
from yrc.modules.files.service import read_verified
from yrc.modules.files.storage import Storage, get_storage
from yrc.modules.ocr.providers import DisabledProvider, OCRProvider, TesseractProvider
from yrc.modules.requests.contracts import RequestCreate

MANDATORY_FIELDS = {
    "patient_name", "required_blood_group", "component_type", "units_required", "hospital_name",
}
OCR_FIELDS = MANDATORY_FIELDS | {
    "hospital_address", "required_by", "attendant_name", "attendant_phone",
}


def process_one(engine: Engine, storage: Storage, provider: OCRProvider) -> bool:
    token = uuid4()
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE ocr_extractions SET processing_status='FAILED',error_message='LEASE_EXHAUSTED',
                processed_at=NOW(),lease_token=NULL,lease_until=NULL
            WHERE processing_status='PROCESSING' AND lease_until < NOW() AND attempts >= 3
        """))
        job = conn.execute(text("""
            SELECT id,file_asset_id FROM ocr_extractions
            WHERE attempts < 3 AND (processing_status='QUEUED'
                OR (processing_status='PROCESSING' AND lease_until < NOW()))
            ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1
        """)).mappings().first()
        if job is None:
            return False
        conn.execute(text("""
            UPDATE ocr_extractions SET processing_status='PROCESSING',attempts=attempts+1,
                lease_token=:token,lease_until=NOW()+INTERVAL '10 minutes',engine_name=:engine
            WHERE id=:id
        """), {"token": token, "id": job["id"], "engine": provider.name})
        asset = conn.execute(text("SELECT * FROM file_assets WHERE id=:id"),
                             {"id": job["file_asset_id"]}).mappings().one()
    fields, confidence, raw, error = {}, {}, None, None
    try:
        result = provider.extract(read_verified(storage, asset), asset["mime_type"])
        for key in OCR_FIELDS.intersection(result.fields):
            info = RequestCreate.model_fields[key]
            try:
                annotation = Annotated[info.annotation, *info.metadata] if info.metadata \
                    else info.annotation
                value = TypeAdapter(annotation).validate_python(result.fields[key])
                if isinstance(value, str):
                    value = value.strip()
                    if not value:
                        continue
                score = float(result.confidence.get(key, 0))
                if not math.isfinite(score) or not 0 <= score <= 1 or value is None:
                    continue
                fields[key], confidence[key] = value, score
            except (ValidationError, ValueError, TypeError):
                continue
        raw = result.raw_text[:100_000]
        status = "SUCCEEDED" if MANDATORY_FIELDS <= fields.keys() else "PARTIAL"
        if not fields:
            status, error = "FAILED", "NO_SUPPORTED_FIELDS"
    except Exception:
        status = "FAILED"
        error = "NOT_CONFIGURED" if provider.name == "disabled" else "EXTRACTION_FAILED"
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE ocr_extractions SET processing_status=:status,
                extracted_fields=CAST(:fields AS jsonb),field_confidence=CAST(:confidence AS jsonb),
                raw_text=:raw,error_message=:error,processed_at=NOW(),lease_token=NULL,lease_until=NULL
            WHERE id=:id AND lease_token=:token AND processing_status='PROCESSING'
        """), {"status": status, "fields": json.dumps(fields, default=str),
               "confidence": json.dumps(confidence), "raw": raw, "error": error,
               "id": job["id"], "token": token})
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    provider = TesseractProvider() if get_settings().ocr_provider == "tesseract" \
        else DisabledProvider()
    while True:
        worked = process_one(get_engine(), get_storage(), provider)
        if args.once:
            break
        if not worked:
            time.sleep(2)


if __name__ == "__main__":
    main()
