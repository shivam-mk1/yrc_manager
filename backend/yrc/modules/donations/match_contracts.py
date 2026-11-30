from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from yrc.modules.requests.contracts import BloodGroup

MATCH_TRANSITIONS = {
    "IDENTIFIED": {"CONTACTED", "DECLINED", "WITHDRAWN"},
    "CONTACTED": {"CONFIRMED", "DECLINED", "WITHDRAWN"},
    "CONFIRMED": {"DECLINED", "WITHDRAWN"},
}


class MatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    donor_profile_id: UUID


class MatchUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["CONTACTED", "CONFIRMED", "DECLINED", "WITHDRAWN"]
    version: int = Field(ge=1)


class Match(BaseModel):
    id: UUID
    request_id: UUID
    donor_profile_id: UUID
    arranged_by_user_id: UUID
    match_status: str
    version: int
    created_at: datetime
    required_blood_group: BloodGroup
    donor_blood_group: BloodGroup


class MatchPage(BaseModel):
    items: list[Match]
    limit: int
    offset: int


class MatchEvent(BaseModel):
    id: int
    match_id: UUID
    request_id: UUID
    actor_user_id: UUID | None
    event_type: str
    old_status: str | None
    new_status: str
    version: int
    created_at: datetime
