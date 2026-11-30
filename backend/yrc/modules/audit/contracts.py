from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class AuditEvent(BaseModel):
    id: int
    actor_user_id: UUID | None
    action: str
    entity_type: str
    entity_id: UUID | None
    domain_id: UUID | None
    after_data: dict[str, str | int | bool | list[str] | None]
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEvent]
    next_before_id: int | None
