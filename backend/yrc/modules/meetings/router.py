from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Engine

from yrc.core.db import get_engine
from yrc.modules.access.dependencies import current_principal
from yrc.modules.access.policy import Principal
from yrc.modules.meetings import service
from yrc.modules.meetings.contracts import (
    Absence,
    AbsenceCreate,
    AbsenceHistoryPage,
    AbsencePage,
    AbsenceTransition,
    ActivityPage,
    Attendance,
    AttendanceHistoryPage,
    AttendancePage,
    Audience,
    MarkAttendance,
    Meeting,
    MeetingCreate,
    MeetingPage,
    MeetingReport,
    MeetingState,
    MeetingTransition,
    MeetingUpdate,
    RecipientPage,
)

router = APIRouter(prefix="/meetings", tags=["Meetings and attendance"])
Database = Annotated[Engine, Depends(get_engine)]
Authenticated = Annotated[Principal, Depends(current_principal)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.post("", response_model=Meeting, status_code=201)
def create(data: MeetingCreate, actor: Authenticated, engine: Database):
    return service.create(engine, actor, data)


@router.get("", response_model=MeetingPage)
def listing(
    domain_id: UUID,
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
    status: MeetingState | None = None,
):
    return service.listing(engine, actor, domain_id, limit, offset, status)


@router.get("/{meeting_id}", response_model=Meeting)
def detail(meeting_id: UUID, actor: Authenticated, engine: Database):
    return service.detail(engine, actor, meeting_id)


@router.patch("/{meeting_id}", response_model=Meeting)
def update(meeting_id: UUID, data: MeetingUpdate, actor: Authenticated, engine: Database):
    return service.update(engine, actor, meeting_id, data)


@router.post("/{meeting_id}/state", response_model=Meeting)
def state(meeting_id: UUID, data: MeetingTransition, actor: Authenticated, engine: Database):
    return service.transition(engine, actor, meeting_id, data)


@router.get("/{meeting_id}/audience", response_model=RecipientPage)
def audience(
    meeting_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.audience(engine, actor, meeting_id, limit, offset)


@router.get("/{meeting_id}/targeting", response_model=Audience)
def targeting(meeting_id: UUID, actor: Authenticated, engine: Database):
    return service.targeting(engine, actor, meeting_id)


@router.get("/{meeting_id}/attendance", response_model=AttendancePage)
def attendance(
    meeting_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.attendance(engine, actor, meeting_id, limit, offset)


@router.get("/{meeting_id}/attendance/me", response_model=AttendancePage)
def own_attendance(
    meeting_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.attendance(engine, actor, meeting_id, limit, offset, True)


@router.put("/{meeting_id}/attendance/{user_id}", response_model=Attendance)
def mark(
    meeting_id: UUID, user_id: UUID, data: MarkAttendance, actor: Authenticated, engine: Database
):
    return service.mark_attendance(engine, actor, meeting_id, user_id, data)


@router.get("/{meeting_id}/attendance/{user_id}/history", response_model=AttendanceHistoryPage)
def attendance_history(
    meeting_id: UUID,
    user_id: UUID,
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
):
    return service.protected_history(engine, actor, meeting_id, user_id, limit, offset)


@router.post("/{meeting_id}/absence-requests", response_model=Absence, status_code=201)
def request_absence(meeting_id: UUID, data: AbsenceCreate, actor: Authenticated, engine: Database):
    return service.request_absence(engine, actor, meeting_id, data)


@router.get("/{meeting_id}/absence-requests", response_model=AbsencePage)
def absences(
    meeting_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.absences(engine, actor, meeting_id, limit, offset)


@router.patch("/{meeting_id}/absence-requests/{request_id}", response_model=Absence)
def decide(
    meeting_id: UUID,
    request_id: UUID,
    data: AbsenceTransition,
    actor: Authenticated,
    engine: Database,
):
    return service.decide_absence(engine, actor, meeting_id, request_id, data)


@router.get(
    "/{meeting_id}/absence-requests/{request_id}/history", response_model=AbsenceHistoryPage
)
def absence_history(
    meeting_id: UUID,
    request_id: UUID,
    actor: Authenticated,
    engine: Database,
    limit: Limit = 25,
    offset: Offset = 0,
):
    return service.protected_history(
        engine, actor, meeting_id, request_id, limit, offset, absence=True
    )


@router.get("/{meeting_id}/history", response_model=ActivityPage)
def history(
    meeting_id: UUID, actor: Authenticated, engine: Database, limit: Limit = 25, offset: Offset = 0
):
    return service.history(engine, actor, meeting_id, limit, offset)


@router.get("/{meeting_id}/report", response_model=MeetingReport)
def report(meeting_id: UUID, actor: Authenticated, engine: Database):
    return service.report(engine, actor, meeting_id)
