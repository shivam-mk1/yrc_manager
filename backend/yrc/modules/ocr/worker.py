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
from yrc.modules.ocr.providers import DisabledProvider, Extraction, OCRProvider, TesseractProvider
from yrc.modules.public_media import documents
from yrc.modules.public_media import repository as media_repo
from yrc.modules.public_media.provider import get_public_media
from yrc.modules.requests.contracts import RequestCreate

MANDATORY_FIELDS = {
    "patient_name",
    "required_blood_group",
    "component_type",
    "units_required",
    "hospital_name",
}
OCR_FIELDS = MANDATORY_FIELDS | {
    "hospital_address",
    "required_by",
    "attendant_name",
    "attendant_phone",
}


def process_one(engine: Engine, storage: Storage, provider: OCRProvider, public_media=None) -> bool:
    token = uuid4()
    with engine.begin() as conn:
        conn.execute(
            text("""
            UPDATE ocr_extractions SET processing_status='FAILED',error_message='LEASE_EXHAUSTED',
                processed_at=NOW(),lease_token=NULL,lease_until=NULL
            WHERE processing_status='PROCESSING' AND lease_until < NOW() AND attempts >= 3
        """)
        )
        job = (
            conn.execute(
                text("""
            SELECT id,file_asset_id,requisition_document_id FROM ocr_extractions
            WHERE attempts < 3 AND (processing_status='QUEUED'
                OR (processing_status='PROCESSING' AND lease_until < NOW()))
            ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1
        """)
            )
            .mappings()
            .first()
        )
        if job is None:
            return False
        conn.execute(
            text("""
            UPDATE ocr_extractions SET processing_status='PROCESSING',attempts=attempts+1,
                lease_token=:token,lease_until=NOW()+INTERVAL '10 minutes',engine_name=:engine
            WHERE id=:id
        """),
            {"token": token, "id": job["id"], "engine": provider.name},
        )
        asset = (
            conn.execute(
                text("SELECT * FROM file_assets WHERE id=:id"), {"id": job["file_asset_id"]}
            )
            .mappings()
            .one()
        )
        page_assets = (
            media_repo.ordered_assets(conn, job["requisition_document_id"])
            if job["requisition_document_id"]
            else None
        )
    page_results = None
    fields, confidence, raw, error = {}, {}, None, None
    try:
        if page_assets is not None:
            public_media = public_media or get_public_media()
            result, page_results = extract_pages(provider, public_media, page_assets)
        else:
            result = provider.extract(read_verified(storage, asset), asset["mime_type"])
        fields, confidence = validated_fields(result)
        raw = result.raw_text[:100_000]
        status = "SUCCEEDED" if MANDATORY_FIELDS <= fields.keys() else "PARTIAL"
        if page_results and any(p["status"] == "FAILED" for p in page_results):
            status, error = ("PARTIAL" if fields else "FAILED"), "PARTIAL_PAGE_FAILURE"
        if page_results and provider.name == "disabled":
            status, error = "FAILED", "NOT_CONFIGURED"
        if not fields and error is None:
            status, error = "FAILED", "NO_SUPPORTED_FIELDS"
    except Exception:
        status = "FAILED"
        error = "NOT_CONFIGURED" if provider.name == "disabled" else "EXTRACTION_FAILED"
    with engine.begin() as conn:
        conn.execute(
            text("""
            UPDATE ocr_extractions SET processing_status=:status,
                extracted_fields=CAST(:fields AS jsonb),field_confidence=CAST(:confidence AS jsonb),
                raw_text=:raw,error_message=:error,page_results=CAST(:pages AS jsonb),
                processed_at=NOW(),lease_token=NULL,lease_until=NULL
            WHERE id=:id AND lease_token=:token AND processing_status='PROCESSING'
        """),
            {
                "status": status,
                "fields": json.dumps(fields, default=str),
                "confidence": json.dumps(confidence),
                "raw": raw,
                "error": error,
                "pages": json.dumps(page_results),
                "id": job["id"],
                "token": token,
            },
        )
    return True


def validated_fields(result):
    fields, confidence = {}, {}
    for key in OCR_FIELDS.intersection(result.fields):
        info = RequestCreate.model_fields[key]
        try:
            annotation = (
                Annotated[info.annotation, *info.metadata] if info.metadata else info.annotation
            )
            value = TypeAdapter(annotation).validate_python(result.fields[key])
            if isinstance(value, str):
                value = value.strip()
            score = float(result.confidence.get(key, 0))
            if value is None or value == "" or not math.isfinite(score) or not 0 <= score <= 1:
                continue
            fields[key], confidence[key] = value, score
        except (ValidationError, ValueError, TypeError):
            continue
    return fields, confidence


def extract_pages(provider, public_media, assets):
    fields, confidence, conflicting, raw, results = {}, {}, set(), [], []
    per_page = 90000 // max(1, len(assets))
    for asset in assets:
        number = asset["page_number"]
        raw.append(f"--- PAGE {number} ---")
        try:
            result = provider.extract(
                documents.read_verified(public_media, asset), asset["mime_type"]
            )
            # Normalize/validate each field before conflict comparison;invalid OCR is omitted.
            accepted, scores = validated_fields(result)
            for key, value in accepted.items():
                score = scores[key]
                if key in conflicting:
                    continue
                if key in fields and fields[key] != value:
                    conflicting.add(key)
                    fields.pop(key, None)
                    confidence.pop(key, None)
                else:
                    fields[key] = value
                    confidence[key] = min(score, confidence.get(key, score))
            raw.append(result.raw_text[:per_page])
            results.append(
                {
                    "page_number": number,
                    "status": "PROCESSED",
                    "field_confidence": scores,
                    "fields_found": sorted(accepted),
                }
            )
        except Exception:
            raw.append("[PAGE OCR FAILED]")
            results.append(
                {"page_number": number, "status": "FAILED", "error_code": "EXTRACTION_FAILED"}
            )
    return Extraction(fields, confidence, "\n".join(raw)), results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    provider = (
        TesseractProvider() if get_settings().ocr_provider == "tesseract" else DisabledProvider()
    )
    while True:
        worked = process_one(get_engine(), get_storage(), provider)
        if args.once:
            break
        if not worked:
            time.sleep(2)


if __name__ == "__main__":
    main()
