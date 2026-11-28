from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import Engine, text

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal, require
from yrc.modules.access.policy import Principal
from yrc.modules.users import service
from yrc.modules.users.contracts import RolePermissionsUpdate, UserUpdate

router = APIRouter(tags=["Administration"])
Database = Annotated[Engine, Depends(get_engine)]
Admin = Annotated[Principal, Depends(require("users.manage"))]


@router.get("/users")
def users(
    actor: Admin, engine: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT u.id, u.login_email, p.full_name, r.name AS role, u.is_active, u.created_at
            FROM users u JOIN people p ON p.id = u.person_id JOIN roles r ON r.id = u.role_id
            ORDER BY u.created_at DESC, u.id LIMIT :limit OFFSET :offset
        """), {"limit": limit, "offset": offset}).mappings().all()
    return {"items": [dict(r) for r in rows], "limit": limit, "offset": offset}


@router.patch("/users/{user_id}", status_code=204)
def update(user_id: UUID, data: UserUpdate, actor: Admin, engine: Database):
    service.update_user(engine, actor, user_id, data)
    return Response(status_code=204)


@router.get("/roles")
def roles(actor: Admin, engine: Database):
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT r.id, r.name, r.hierarchy_level,
                COALESCE(array_agg(rp.permission_key ORDER BY rp.permission_key)
                    FILTER (WHERE rp.permission_key IS NOT NULL), ARRAY[]::varchar[])
                    AS permissions
            FROM roles r LEFT JOIN role_permissions rp ON rp.role_id = r.id
            GROUP BY r.id ORDER BY r.hierarchy_level DESC
        """)).mappings().all()
    return {"items": [dict(r) for r in rows]}


@router.put("/roles/{role_id}/permissions", status_code=204)
def permissions(
    role_id: int, data: RolePermissionsUpdate, engine: Database,
    actor: Annotated[Principal, Depends(require("permissions.manage"))],
):
    service.set_permissions(engine, actor, role_id, data)
    return Response(status_code=204)


@router.get("/domains")
def domains(actor: Annotated[Principal, Depends(current_principal)], engine: Database):
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id, name FROM domains WHERE is_active ORDER BY name"))
        return {"items": [dict(r) for r in rows.mappings()]}
