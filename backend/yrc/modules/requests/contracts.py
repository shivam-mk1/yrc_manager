from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

BloodGroup = Literal["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
Component = Literal["WHOLE_BLOOD", "RDP", "SDP", "OTHER"]
RequestStatus = Literal[
    "OPEN", "IN_PROGRESS", "PARTIALLY_FULFILLED", "FULFILLED", "CANCELLED", "EXPIRED",
]


class RequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    requisition_file_id: UUID
    ocr_extraction_id: UUID
    domain_id: UUID
    patient_name: str = Field(min_length=1, max_length=160)
    required_blood_group: BloodGroup
    component_type: Component
    units_required: Decimal = Field(gt=0, le=Decimal("999.99"), decimal_places=2)
    hospital_name: str = Field(min_length=1, max_length=200)
    hospital_address: str | None = Field(default=None, max_length=2000)
    required_by: AwareDatetime | None = None
    attendant_name: str | None = Field(default=None, max_length=160)
    attendant_phone: str | None = Field(default=None, min_length=7, max_length=25,
                                        pattern=r"^\+?[0-9 ()-]+$")
    additional_notes: str | None = Field(default=None, max_length=4000)


class Summary(BaseModel):
    id: UUID
    request_code: int
    domain_id: UUID
    required_blood_group: BloodGroup
    component_type: Component
    units_required: Decimal
    hospital_name: str
    required_by: datetime | None
    status: RequestStatus
    created_at: datetime


class Details(Summary):
    sensitive_access: bool
    patient_name: str | None = None
    hospital_address: str | None = None
    attendant_name: str | None = None
    attendant_phone: str | None = None
    additional_notes: str | None = None
    requisition_file_id: UUID | None = None
    ocr_extraction_id: UUID | None = None
    created_by_user_id: UUID | None = None


class RequestPage(BaseModel):
    items: list[Summary]
    limit: int
    offset: int
