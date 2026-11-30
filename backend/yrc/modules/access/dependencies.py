from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Engine, text

from yrc.core.db import get_engine
from yrc.core.security import token_digest
from yrc.modules.access.policy import Principal

bearer = HTTPBearer(auto_error=False)


def current_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> Principal:
    unauthorized = HTTPException(
        status_code=401, detail="Session missing, expired or revoked",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or len(credentials.credentials) > 256:
        raise unauthorized
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT u.id AS user_id, s.id AS session_id, r.name AS role
            FROM auth_sessions s JOIN users u ON u.id = s.user_id
            JOIN roles r ON r.id = u.role_id
            WHERE s.token_hash = :digest AND s.revoked_at IS NULL
              AND s.expires_at > NOW() AND u.is_active
        """), {"digest": token_digest(credentials.credentials)}).mappings().first()
        if row is None:
            raise unauthorized
        permissions = conn.execute(text("""
            SELECT rp.permission_key FROM role_permissions rp
            JOIN users u ON u.role_id = rp.role_id WHERE u.id = :user_id
        """), {"user_id": row["user_id"]}).scalars().all()
        domains = conn.execute(text("""
            SELECT ud.domain_id FROM user_domains ud JOIN domains d ON d.id = ud.domain_id
            WHERE ud.user_id = :user_id AND d.is_active AND ud.is_active
        """), {"user_id": row["user_id"]}).scalars().all()
        return Principal(**row, permissions=frozenset(permissions), domain_ids=frozenset(domains))


def require(permission: str):
    def dependency(actor: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if not actor.can(permission):
            raise HTTPException(status_code=403, detail="Permission denied")
        return actor
    return dependency
