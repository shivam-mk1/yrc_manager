from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from yrc.core.config import Settings, get_settings
from yrc.core.db import get_engine
from yrc.core.errors import ServiceError
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.donations import goodies, matching, photos, service
from yrc.modules.donations.contracts import (
    DonationCreate,
    DonationDetail,
    DonationPage,
    GoodiesEvent,
    GoodiesOverride,
    PhotoUpload,
)
from yrc.modules.donations.goodies import GoodiesPage
from yrc.modules.donations.match_contracts import (
    Match,
    MatchCreate,
    MatchEvent,
    MatchPage,
    MatchUpdate,
)
from yrc.modules.files.storage import Storage, get_storage
from yrc.modules.requests.contracts import BloodGroup

router = APIRouter(tags=["Donations, matching and goodies"])
Database = Annotated[Engine, Depends(get_engine)]
Actor = Annotated[Principal, Depends(current_principal)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.post("/requests/{request_id}/matches", response_model=Match, status_code=201)
def create_match(request_id: UUID, data: MatchCreate, actor: Actor, engine: Database):
    return matching.create(engine, actor, request_id, data.donor_profile_id)


@router.get("/requests/{request_id}/matches", response_model=MatchPage)
def matches(request_id: UUID, actor: Actor, engine: Database,
            limit: Limit = 25, offset: Offset = 0):
    return matching.listing(engine, actor, request_id, limit, offset)


@router.patch("/requests/{request_id}/matches/{match_id}", response_model=Match)
def update_match(request_id: UUID, match_id: UUID, data: MatchUpdate,
                 actor: Actor, engine: Database):
    return matching.update(engine, actor, request_id, match_id, data)


@router.get("/requests/{request_id}/matches/{match_id}/history", response_model=list[MatchEvent])
def match_history(request_id: UUID, match_id: UUID, actor: Actor, engine: Database,
                  limit: Limit = 25, offset: Offset = 0):
    return matching.history(engine, actor, request_id, match_id, limit, offset)


@router.post("/donations", response_model=DonationDetail, status_code=201)
def record(data: DonationCreate, actor: Actor, engine: Database):
    return service.create(engine, actor, data)


@router.get("/donations", response_model=DonationPage)
def donations(actor: Actor, engine: Database, limit: Limit = 25, offset: Offset = 0):
    return service.listing(engine, actor, limit, offset)


@router.get("/donations/{donation_id}", response_model=DonationDetail)
def donation(donation_id: UUID, actor: Actor, engine: Database):
    return service.get(engine, actor, donation_id)


@router.get("/donations/{donation_id}/history", response_model=list[GoodiesEvent])
def history(donation_id: UUID, actor: Actor, engine: Database,
            limit: Limit = 25, offset: Offset = 0):
    return service.history(engine, actor, donation_id, limit, offset)


@router.get("/goodies", response_model=GoodiesPage)
def queue(actor: Actor, engine: Database, limit: Limit = 25, offset: Offset = 0,
          status: Literal["PENDING", "PROVIDED"] | None = None, donor_id: UUID | None = None,
          blood_group: BloodGroup | None = None, donation_date: date | None = None):
    return goodies.listing(
        engine, actor, status, donor_id, blood_group, donation_date, limit, offset,
    )


@router.post("/donations/{donation_id}/goodies/provided", response_model=GoodiesEvent)
def provide(donation_id: UUID, actor: Actor, engine: Database):
    return service.provide(engine, actor, donation_id)


@router.post("/donations/{donation_id}/goodies/override", response_model=GoodiesEvent)
def override(donation_id: UUID, data: GoodiesOverride, actor: Actor, engine: Database):
    return service.override(engine, actor, donation_id, data)


@router.post("/donations/{donation_id}/photo", status_code=201, response_model=PhotoUpload)
async def upload_photo(
    donation_id: UUID, request: Request, actor: Actor, engine: Database,
    storage: Annotated[Storage, Depends(get_storage)],
    settings: Annotated[Settings, Depends(get_settings)],
    filename: Annotated[str, Query(min_length=1, max_length=255)],
):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > settings.upload_max_bytes:
            raise ServiceError(413, "Photograph exceeds upload limit")
        data.extend(chunk)
    asset = await run_in_threadpool(photos.attach, engine, storage, actor, donation_id, bytes(data),
                                    filename, request.headers.get("content-type", ""),
                                    settings.upload_max_bytes)
    return PhotoUpload(photo_file_id=asset)


@router.get("/files/donation-photos/{asset_id}/content")
def photo(asset_id: UUID, actor: Actor, engine: Database,
          storage: Annotated[Storage, Depends(get_storage)]):
    data, mime = photos.download(engine, storage, actor, asset_id)
    suffix = "png" if mime == "image/png" else "jpg"
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="donation.{suffix}"',
        "Content-Security-Policy": "sandbox; default-src 'none'",
    })
