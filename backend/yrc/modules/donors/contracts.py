import re
from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from yrc.modules.requests.contracts import BloodGroup

Category = Literal["MALE", "FEMALE", "UNSPECIFIED"]


def normalized_phone(value: str) -> str:
    result = re.sub(r"[ ()-]", "", value)
    if not re.fullmatch(r"\+?[0-9]{7,15}", result):
        raise ValueError("Invalid phone number")
    return result


class DonorIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=160)
    email: EmailStr
    phone: str = Field(min_length=7, max_length=25)
    is_student: bool
    roll_number: str | None = Field(default=None, max_length=40)
    blood_group: BloodGroup
    interval_category: Category

    @field_validator("full_name", "roll_number")
    @classmethod
    def plain_identity_text(cls, value):
        if value is not None and any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Identity text contains control characters")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        return str(value).lower()

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value):
        return normalized_phone(value)

    @model_validator(mode="after")
    def student_roll(self):
        if self.is_student and not self.roll_number:
            raise ValueError("Student roll number is required")
        if not self.is_student:
            self.roll_number = None
        return self


class DonorCreate(DonorIdentity):
    domain_id: UUID
    person_id: UUID | None = None


class DonorUpdate(DonorIdentity):
    version: int = Field(ge=1)
    is_active: bool = True


class SelfProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    blood_group: BloodGroup
    interval_category: Category


class DonorSummary(BaseModel):
    image_asset_id: UUID | None = None
    image_url: str | None = None
    id: UUID
    full_name: str
    blood_group: BloodGroup
    interval_category: Category
    is_student: bool
    is_active: bool
    configured_interval_months: int | None
    last_donation_date: date | None
    days_since_last_donation: int | None
    interval_months: int | None
    estimated_next_date: date | None
    estimate_available: bool
    remaining_days: int | None
    tracking_label: str


class DonorDetail(DonorSummary):
    person_id: UUID
    email: str
    phone: str
    roll_number: str | None
    version: int


class DonorPage(BaseModel):
    items: list[DonorSummary]
    limit: int
    offset: int
