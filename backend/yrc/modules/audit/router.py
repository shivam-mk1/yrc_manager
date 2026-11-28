from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine, text

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import require
from yrc.modules.access.policy import Principal

router = APIRouter(prefix="/audit", tags=["Audit"])


@router.get("")
def audit(
    actor: Annotated[Principal, Depends(require("audit.view"))],
    engine: Annotated[Engine, Depends(get_engine)],
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
):
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT id, actor_user_id, action, entity_type, entity_id, after_data, created_at
            FROM audit_logs WHERE
                (CAST(:cursor AS bigint) IS NULL OR id < CAST(:cursor AS bigint))
            ORDER BY id DESC LIMIT :limit
        """), {"cursor": before_id, "limit": limit}).mappings().all()
    return {"items": [dict(r) for r in rows],
            "next_before_id": rows[-1]["id"] if len(rows) == limit else None}
