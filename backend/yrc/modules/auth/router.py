from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import Engine, text

from yrc.core.config import Settings, get_settings
from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal, require
from yrc.modules.access.policy import Principal
from yrc.modules.auth import service
from yrc.modules.auth.contracts import InvitationAccept, InvitationCreate, Login

router = APIRouter(prefix="/auth", tags=["Authentication"])
Database = Annotated[Engine, Depends(get_engine)]
Configuration = Annotated[Settings, Depends(get_settings)]
Authenticated = Annotated[Principal, Depends(current_principal)]


@router.post("/login")
def login(data: Login, engine: Database, settings: Configuration):
    return service.login(engine, settings, data)


@router.post("/logout", status_code=204)
def logout(actor: Authenticated, engine: Database):
    service.logout(engine, actor)
    return Response(status_code=204)


@router.get("/me")
def me(actor: Authenticated, engine: Database):
    with engine.connect() as conn:
        profile = conn.execute(text("""
            SELECT p.full_name, u.login_email, p.is_student, p.roll_number
            FROM users u JOIN people p ON p.id = u.person_id WHERE u.id = :id
        """), {"id": actor.user_id}).mappings().one()
    return {"id": actor.user_id, "role": actor.role, **profile,
            "permissions": sorted(actor.permissions),
            "domain_ids": sorted(actor.domain_ids)}


@router.post("/invitations", status_code=201)
def invite(
    data: InvitationCreate, engine: Database, settings: Configuration,
    actor: Annotated[Principal, Depends(require("users.manage"))],
):
    return service.invite(engine, settings, actor, data)


@router.post("/invitations/accept", status_code=201)
def accept(data: InvitationAccept, engine: Database):
    return {"user_id": service.accept_invitation(engine, data)}
