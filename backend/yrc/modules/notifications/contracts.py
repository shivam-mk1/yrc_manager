from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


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


class DeviceRegister(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: SecretStr = Field(min_length=20, max_length=4096)
    platform: Literal["ANDROID", "IOS", "WEB"]

    @field_validator("token")
    @classmethod
    def valid_token(cls, value):
        if any(not 33 <= ord(c) <= 126 for c in value.get_secret_value()):
            raise ValueError("Invalid registration token")
        return value


class Device(BaseModel):
    id: UUID
    platform: Literal["ANDROID", "IOS", "WEB"]
    is_active: bool
    last_seen_at: datetime


class DevicePage(BaseModel):
    items: list[Device]
    limit: int
    offset: int


class DeliveryHealth(BaseModel):
    states: dict[str, int]
    oldest_due_at: datetime | None
