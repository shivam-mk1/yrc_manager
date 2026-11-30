from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import Engine

from yrc.core.config import Settings, get_settings
from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.notifications import delivery, devices, service
from yrc.modules.notifications.contracts import (
    DeliveryHealth,
    Device,
    DevicePage,
    DeviceRegister,
    Notification,
    NotificationPage,
    UnreadCount,
)

router = APIRouter(prefix="/notifications", tags=["In-app notifications"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]
device_router = APIRouter(prefix="/devices", tags=["Own push devices"])


@device_router.post("", response_model=Device, status_code=201)
def register_device(data: DeviceRegister, actor: Authenticated, engine: Database,
                    settings: Annotated[Settings, Depends(get_settings)]):
    return devices.register(engine, actor, data, settings)


@device_router.get("", response_model=DevicePage)
def own_devices(actor: Authenticated, engine: Database,
                limit: Annotated[int, Query(ge=1, le=100)] = 25,
                offset: Annotated[int, Query(ge=0)] = 0):
    return devices.listing(engine, actor, limit, offset)


@device_router.delete("/{device_id}", status_code=204)
def remove_device(device_id: UUID, actor: Authenticated, engine: Database):
    devices.remove(engine, actor, device_id)
    return Response(status_code=204)


@router.get("/delivery-health", response_model=DeliveryHealth)
def delivery_health(actor: Authenticated, engine: Database):
    return delivery.health(engine, actor)


@router.get("", response_model=NotificationPage)
def notifications(
    actor: Authenticated, engine: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0, unread_only: bool = False,
):
    return service.list_notifications(engine, actor, limit, offset, unread_only)


@router.get("/unread-count", response_model=UnreadCount)
def unread(actor: Authenticated, engine: Database):
    return service.unread_count(engine, actor)


@router.get("/{notification_id}", response_model=Notification)
def notification(notification_id: UUID, actor: Authenticated, engine: Database):
    return service.get_notification(engine, actor, notification_id)


@router.patch("/{notification_id}/read", response_model=Notification)
def read(notification_id: UUID, actor: Authenticated, engine: Database):
    return service.mark_read(engine, actor, notification_id)
