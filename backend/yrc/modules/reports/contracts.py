from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel


class Overview(BaseModel):
    domain_id: UUID | None
    starts_at: datetime
    ends_at: datetime
    metrics: dict[str, dict[str, int]]
    donated_units: Decimal
    membership_basis: str = "Current active-account/domain membership;not historical membership."
    tracking_label: str = (
        "Organizational donation tracking estimate — not medical eligibility or clearance."
    )


class Contribution(BaseModel):
    user_id: UUID
    self_donations: int
    arranged_donations: int
    recorded_donations: int
    request_participations: int
    event_allocations: int
    task_assignments: int
    attendance_marks: int


class ContributionPage(BaseModel):
    items: list[Contribution]
    limit: int
    offset: int
