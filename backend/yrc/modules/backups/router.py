from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.backups import service
from yrc.modules.backups.contracts import (
    Backup,
    BackupHistoryPage,
    BackupPage,
    BackupRequest,
    BackupState,
    Restore,
    RestoreDecision,
    RestoreHistoryPage,
    RestorePage,
    RestoreRequest,
    WorkerHealth,
)

router = APIRouter(tags=["Backup and approved staging recovery"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.post("/backups", response_model=Backup, status_code=202)
def request_backup(data: BackupRequest, actor: Authenticated, engine: Database):
    return service.request_backup(engine, actor, data)


@router.get("/backups", response_model=BackupPage)
def backups(
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
    status: BackupState | None = None,
):
    return service.backups(engine, actor, limit, offset, status)


@router.get("/backups/worker-health", response_model=WorkerHealth)
def health(actor: Authenticated, engine: Database):
    return service.health(engine, actor)


@router.get("/backups/{backup_id}", response_model=Backup)
def backup(backup_id: UUID, actor: Authenticated, engine: Database):
    return service.backup_detail(engine, actor, backup_id)


@router.get("/backups/{backup_id}/history", response_model=BackupHistoryPage)
def backup_history(
    backup_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.history(engine, actor, backup_id, limit, offset)


@router.post("/restores", response_model=Restore, status_code=202)
def request_restore(data: RestoreRequest, actor: Authenticated, engine: Database):
    return service.request_restore(engine, actor, data)


@router.get("/restores", response_model=RestorePage)
def restores(actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0):
    return service.restores(engine, actor, limit, offset)


@router.get("/restores/{restore_id}", response_model=Restore)
def restore(restore_id: UUID, actor: Authenticated, engine: Database):
    return service.restore_detail(engine, actor, restore_id)


@router.post("/restores/{restore_id}/decision", response_model=Restore)
def decide(restore_id: UUID, data: RestoreDecision, actor: Authenticated, engine: Database):
    return service.decide_restore(engine, actor, restore_id, data)


@router.get("/restores/{restore_id}/history", response_model=RestoreHistoryPage)
def restore_history(
    restore_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.history(engine, actor, restore_id, limit, offset, restore=True)
