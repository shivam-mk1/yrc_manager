from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class Notification(BaseModel):
    id: UUID
    notification_type: str
    title: str
    body: str
    reference_type: str | None
    reference_id: UUID | None
    created_at: datetime
    read_at: datetime | None
    push_status: str


class NotificationPage(BaseModel):
    items: list[Notification]
    limit: int
    offset: int


class UnreadCount(BaseModel):
    unread_count: int
