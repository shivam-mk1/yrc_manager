from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class Page(BaseModel):
    page_number: int
    asset_id: UUID
    url: str | None


class Document(BaseModel):
    document_id: UUID
    original_filename: str
    original_mime_type: str
    original_size: int
    source_sha256: str | None
    page_count: int | None
    storage_mode: Literal["PUBLIC_IMAGES", "LEGACY_PRIVATE"]
    pages: list[Page]


class DocumentUpload(Document):
    id: UUID  # First-page compatibility anchor;not the entire document.
    ocr_extraction_id: UUID
    ocr_status: Literal["QUEUED"] = "QUEUED"


class DonorImage(BaseModel):
    donor_id: UUID
    asset_id: UUID
    image_url: str
    version: int
    verified_at: datetime


class LegacyUpload(BaseModel):
    id: UUID
    mime_type: str
    size_bytes: int
    sha256: str
    verified_at: datetime
    asset_type: Literal["REQUISITION_SLIP"]
    ocr_extraction_id: UUID
    ocr_status: Literal["QUEUED"]
