from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from yrc.modules.donors.contracts import Category, DonorIdentity, SelfProfile
from yrc.modules.donors.intervals import organization_today
from yrc.modules.requests.contracts import BloodGroup


class DonationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: UUID
    donation_type: Literal["SELF", "ARRANGED"]
    donation_date: date
    units_donated: Decimal = Field(gt=0, le=Decimal("999.99"), decimal_places=2)
    domain_id: UUID | None = None
    request_id: UUID | None = None
    request_donor_match_id: UUID | None = None
    donor_profile_id: UUID | None = None
    person_id: UUID | None = None
    donor: DonorIdentity | None = None
    self_profile: SelfProfile | None = None

    @model_validator(mode="after")
    def semantics(self):
        if self.donation_date > organization_today():
            raise ValueError("Completed donations cannot be in the future")
        if self.request_id is None and self.domain_id is None:
            raise ValueError("Domain required for an unlinked donation")
        if self.request_donor_match_id is not None and self.request_id is None:
            raise ValueError("Match requires request")
        if self.donation_type == "SELF" and any((
            self.donor, self.donor_profile_id, self.person_id,
        )):
            raise ValueError("Self donor identity is derived from the session")
        if self.donation_type == "ARRANGED" and (
            self.donor is None or self.self_profile is not None
        ):
            raise ValueError("Arranged donation requires full donor identity")
        return self


class DonationSummary(BaseModel):
    id: UUID
    donor_profile_id: UUID
    domain_id: UUID | None
    request_id: UUID | None
    donation_date: date
    donation_type: Literal["SELF", "ARRANGED"]
    units_donated: Decimal
    blood_group_snapshot: BloodGroup
    interval_category_snapshot: Category
    interval_months_applied: int | None
    estimated_next_date: date | None
    tracking_label: str
    goodies_status: str | None = None


class DonationDetail(DonationSummary):
    donor_name_snapshot: str
    email_snapshot: str
    phone_snapshot: str
    is_student_snapshot: bool
    roll_number_snapshot: str | None
    recorded_by_user_id: UUID
    arranged_by_user_id: UUID | None
    self_donor_user_id: UUID | None
    request_donor_match_id: UUID | None
    photo_file_id: UUID | None
    goodies_version: int


class DonationPage(BaseModel):
    items: list[DonationSummary]
    limit: int
    offset: int


class GoodiesOverride(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal["PENDING"]
    version: int = Field(ge=1)
    reason: str = Field(min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, value):
        if "\x00" in value:
            raise ValueError("Correction reason contains a null character")
        return value


class GoodiesEvent(BaseModel):
    id: int
    donation_id: UUID
    actor_user_id: UUID | None
    event_type: str
    old_status: str | None
    new_status: str
    previous_provider_id: UUID | None
    previous_provided_at: datetime | None
    provider_id: UUID | None
    provided_at: datetime | None
    reason: str | None
    version: int
    created_at: datetime


class PhotoUpload(BaseModel):
    photo_file_id: UUID
