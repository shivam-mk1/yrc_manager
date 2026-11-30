from uuid import UUID

from sqlalchemy import Connection, Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.notifications.service import notify_tag
from yrc.modules.requests.coordination_contracts import (
    Activity,
    ActivityPage,
    ParticipantPage,
    Participation,
    ParticipationUpdate,
)
from yrc.modules.requests.transitions import (
    ACTIVE_PARTICIPATION,
    ELIGIBLE_REQUESTS,
    can_join,
    can_report,
)


def _manager_permissions(actor: Principal, tagging: bool = False) -> None:
    needed = {"request.view", "request.manage"}
    if tagging:
        needed.add("request.tag_volunteers")
    if not all(actor.can(key) for key in needed):
        raise ServiceError(403, "Permission denied")


def _self_permissions(actor: Principal) -> None:
    if actor.role != "Volunteer" or not actor.can("request.view") \
            or not actor.can("request.participate"):
        raise ServiceError(403, "Volunteer participation permission required")


def _request(conn: Connection, actor: Principal, request_id: UUID, *,
             manager: bool, mutate: bool):
    lock = " FOR UPDATE" if mutate else ""
    request = conn.execute(text("""
        SELECT id,domain_id,status FROM blood_requests WHERE id=:id
    """ + lock), {"id": request_id}).mappings().first()
    if request is None:
        raise ServiceError(404, "Request not found")
    scoped = actor.manages_domain(request["domain_id"]) if manager \
        else request["domain_id"] in actor.domain_ids
    if not scoped:
        raise ServiceError(404, "Request not found")
    active = conn.execute(text("SELECT is_active FROM domains WHERE id=:id FOR SHARE"),
                          {"id": request["domain_id"]}).scalar_one()
    if not active:
        raise ServiceError(404, "Request not found")
    if mutate and request["status"] not in ELIGIBLE_REQUESTS:
        raise ServiceError(409, "Request is closed for coordination")
    return request


def _eligible_volunteer(conn: Connection, request, user_id: UUID) -> None:
    eligible = conn.execute(text("""
        SELECT u.id FROM users u JOIN roles r ON r.id=u.role_id
        JOIN user_domains ud ON ud.user_id=u.id
        WHERE u.id=:user AND u.is_active AND r.name='Volunteer'
          AND ud.is_active AND ud.domain_id=:domain
        FOR SHARE OF u,ud
    """), {"user": user_id, "domain": request["domain_id"]}).scalar_one_or_none()
    if eligible is None:
        raise ServiceError(422, "Active Volunteer in the request domain required")


def _participant(conn: Connection, request_id: UUID, user_id: UUID, *, lock: bool = True):
    suffix = " FOR UPDATE" if lock else ""
    return conn.execute(text("""
        SELECT * FROM request_volunteers WHERE request_id=:request AND volunteer_user_id=:user
    """ + suffix), {"request": request_id, "user": user_id}).mappings().first()


def _event(conn: Connection, actor: Principal, participant, event: str,
           old_status: str | None, *, manager: bool = False) -> None:
    event_id = conn.execute(text("""
        INSERT INTO request_activity(request_id,actor_user_id,participant_id,event_type,
            old_status,new_status,tag_version)
        VALUES (:request,:actor,:participant,:event,:old,:new,:tag_version) RETURNING id
    """), {"request": participant["request_id"], "actor": actor.user_id,
           "participant": participant["id"], "event": event, "old": old_status,
           "new": participant["participation_status"],
           "tag_version": participant["tag_version"]}).scalar_one()
    if event in {"TAGGED", "TAG_REMOVED"}:
        notify_tag(conn, event_id, participant["request_id"],
                   participant["volunteer_user_id"], event)
    if manager:
        append_audit(conn, actor.user_id, f"request.{event.lower()}", "request_participant",
                     participant["id"], {"request_id": str(participant["request_id"]),
                                         "tag_version": participant["tag_version"]})


def tag(engine: Engine, actor: Principal, request_id: UUID, user_id: UUID,
        expected_tag_version: int = 0) -> Participation:
    _manager_permissions(actor, tagging=True)
    with engine.begin() as conn:
        request = _request(conn, actor, request_id, manager=True, mutate=True)
        _eligible_volunteer(conn, request, user_id)
        previous = _participant(conn, request_id, user_id)
        if (previous["tag_version"] if previous else 0) != expected_tag_version:
            raise ServiceError(409, "Tag version conflict")
        if previous and (previous["tag_active"] or previous["participation_status"] == "DONE"):
            raise ServiceError(409, "Participant already tagged or completed")
        values = {"request": request_id, "user": user_id, "actor": actor.user_id}
        if previous is None:
            row = conn.execute(text("""
                INSERT INTO request_volunteers(request_id,volunteer_user_id,participation_source,
                    tagged_by_user_id,tag_active,current_tagged_by_user_id,tag_assigned_at,tag_version)
                VALUES (:request,:user,'TAGGED',:actor,TRUE,:actor,NOW(),1) RETURNING *
            """), values).mappings().one()
        else:
            row = conn.execute(text("""
                UPDATE request_volunteers SET tag_active=TRUE,current_tagged_by_user_id=:actor,
                    tag_assigned_at=NOW(),tag_removed_at=NULL,tag_removed_by_user_id=NULL,
                    tag_version=tag_version+1,participation_status=CASE
                        WHEN participation_status IN ('UNAVAILABLE','WITHDRAWN') THEN 'NOTIFIED'
                        ELSE participation_status END
                WHERE request_id=:request AND volunteer_user_id=:user RETURNING *
            """), values).mappings().one()
        _event(conn, actor, row, "TAGGED", previous["participation_status"] if previous else None,
               manager=True)
        return Participation(**row)


def remove_tag(engine: Engine, actor: Principal, request_id: UUID,
               user_id: UUID, tag_version: int) -> None:
    _manager_permissions(actor, tagging=True)
    with engine.begin() as conn:
        _request(conn, actor, request_id, manager=True, mutate=True)
        row = _participant(conn, request_id, user_id)
        if row is None:
            raise ServiceError(404, "Participant not found")
        if not row["tag_active"] or row["tag_version"] != tag_version:
            raise ServiceError(409, "No matching active tag")
        updated = conn.execute(text("""
            UPDATE request_volunteers SET tag_active=FALSE,tag_removed_at=NOW(),
                tag_removed_by_user_id=:actor WHERE id=:id RETURNING *
        """), {"id": row["id"], "actor": actor.user_id}).mappings().one()
        _event(conn, actor, updated, "TAG_REMOVED", row["participation_status"], manager=True)


def join(engine: Engine, actor: Principal, request_id: UUID) -> Participation:
    _self_permissions(actor)
    with engine.begin() as conn:
        request = _request(conn, actor, request_id, manager=False, mutate=True)
        _eligible_volunteer(conn, request, actor.user_id)
        previous = _participant(conn, request_id, actor.user_id)
        current = previous["participation_status"] if previous else None
        if not can_join(current, previous["tag_active"] if previous else False):
            raise ServiceError(409, "Already participating or an assignment response is required")
        if previous is None:
            row = conn.execute(text("""
                INSERT INTO request_volunteers(request_id,volunteer_user_id,
                    participation_source,participation_status)
                VALUES (:request,:user,'SELF_JOINED','WORKING') RETURNING *
            """), {"request": request_id, "user": actor.user_id}).mappings().one()
        else:
            row = conn.execute(text("""
                UPDATE request_volunteers SET participation_status='WORKING'
                WHERE id=:id RETURNING *
            """), {"id": previous["id"]}).mappings().one()
        _event(conn, actor, row, "JOINED", current)
        return Participation(**row)


def update_own(engine: Engine, actor: Principal, request_id: UUID,
               data: ParticipationUpdate) -> Participation:
    _self_permissions(actor)
    with engine.begin() as conn:
        request = _request(conn, actor, request_id, manager=False, mutate=True)
        _eligible_volunteer(conn, request, actor.user_id)
        previous = _participant(conn, request_id, actor.user_id)
        if previous is None:
            raise ServiceError(404, "Participation not found")
        current = previous["participation_status"]
        if previous["version"] != data.version or current == data.status:
            raise ServiceError(409, "Participation version or state conflict")
        if not can_report(current, data.status, previous["tag_active"]):
            raise ServiceError(422, "Invalid participation transition")
        ends_tag = data.status in {"UNAVAILABLE", "WITHDRAWN"} and previous["tag_active"]
        row = conn.execute(text("""
            UPDATE request_volunteers SET participation_status=:status,
                tag_active=CASE WHEN :ends THEN FALSE ELSE tag_active END,
                tag_removed_at=CASE WHEN :ends THEN NOW() ELSE tag_removed_at END,
                tag_removed_by_user_id=CASE WHEN :ends THEN :actor ELSE tag_removed_by_user_id END
            WHERE id=:id RETURNING *
        """), {"status": data.status, "ends": ends_tag,
               "actor": actor.user_id, "id": previous["id"]}).mappings().one()
        event = {"ACKNOWLEDGED": "ACKNOWLEDGED", "UNAVAILABLE": "DECLINED",
                 "WORKING": "WORK_STARTED", "DONOR_FOUND": "DONOR_FOUND",
                 "WITHDRAWN": "WITHDRAWN"}[data.status]
        _event(conn, actor, row, event, current)
        return Participation(**row)


def own(engine: Engine, actor: Principal, request_id: UUID) -> Participation:
    _self_permissions(actor)
    with engine.connect() as conn:
        _request(conn, actor, request_id, manager=False, mutate=False)
        row = _participant(conn, request_id, actor.user_id, lock=False)
        if row is None:
            raise ServiceError(404, "Participation not found")
        return Participation(**row)


def participants(engine: Engine, actor: Principal, request_id: UUID, limit: int,
                 offset: int, active_tags_only: bool) -> ParticipantPage:
    _manager_permissions(actor)
    with engine.connect() as conn:
        _request(conn, actor, request_id, manager=True, mutate=False)
        rows = conn.execute(text("""
            SELECT * FROM request_volunteers WHERE request_id=:request
                AND (NOT :tags OR tag_active) ORDER BY created_at,id LIMIT :limit OFFSET :offset
        """), {"request": request_id, "limit": limit, "offset": offset,
               "tags": active_tags_only}).mappings()
        return ParticipantPage(items=[Participation(**r) for r in rows], limit=limit, offset=offset)


def activity(engine: Engine, actor: Principal, request_id: UUID,
             limit: int, before_id: int | None) -> ActivityPage:
    manager = actor.can("request.view") and actor.can("request.manage")
    if not manager:
        _self_permissions(actor)
    with engine.connect() as conn:
        request = _request(conn, actor, request_id, manager=manager, mutate=False)
        if not manager:
            row = _participant(conn, request_id, actor.user_id, lock=False)
            if row is None or row["participation_status"] not in ACTIVE_PARTICIPATION \
                    or request["status"] not in ELIGIBLE_REQUESTS:
                raise ServiceError(404, "Activity not found")
        rows = conn.execute(text("""
            SELECT a.*,p.volunteer_user_id AS participant_user_id FROM request_activity a
            JOIN request_volunteers p ON p.id=a.participant_id
            WHERE a.request_id=:request AND (CAST(:before AS bigint) IS NULL OR a.id<:before)
            ORDER BY a.id DESC LIMIT :limit
        """), {"request": request_id, "before": before_id, "limit": limit}).mappings().all()
        return ActivityPage(items=[Activity(**r) for r in rows],
                            next_before_id=rows[-1]["id"] if len(rows) == limit else None)
