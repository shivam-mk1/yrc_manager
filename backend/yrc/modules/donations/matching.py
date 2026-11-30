from uuid import UUID

from sqlalchemy import Connection, Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.donations.match_contracts import (
    MATCH_TRANSITIONS,
    Match,
    MatchEvent,
    MatchPage,
    MatchUpdate,
)
from yrc.modules.donors.policy import manages, require
from yrc.modules.requests.transitions import ELIGIBLE_REQUESTS


def request_scope(conn: Connection, actor: Principal, request_id: UUID, mutate: bool):
    for grant in ("request.view", "request.manage", "request.matches.manage"):
        require(actor, grant)
    query = "SELECT * FROM blood_requests WHERE id=:id" + (" FOR UPDATE" if mutate else "")
    row = conn.execute(text(query), {"id": request_id}).mappings().first()
    if row is None or not manages(actor, row["domain_id"]):
        raise ServiceError(404, "Request not found")
    if mutate and row["status"] not in ELIGIBLE_REQUESTS:
        raise ServiceError(409, "Request is closed for matching")
    if not conn.execute(text("SELECT 1 FROM domains WHERE id=:id AND is_active"),
                        {"id": row["domain_id"]}).scalar_one_or_none():
        raise ServiceError(404, "Request not found")
    return row


def record_event(conn: Connection, actor: Principal, match, old: str | None) -> None:
    conn.execute(text("""
        INSERT INTO match_activity(match_id,request_id,actor_user_id,event_type,
            old_status,new_status,version) VALUES (:id,:request,:actor,:event,:old,:new,:version)
    """), {"id": match["id"], "request": match["request_id"], "actor": actor.user_id,
           "event": "CREATED" if old is None else "TRANSITION", "old": old,
           "new": match["match_status"], "version": match["version"]})
    append_audit(conn, actor.user_id, "match.create" if old is None else "match.transition",
                 "donor_match", match["id"],
                 {"old_status": old, "new_status": match["match_status"]})


def present(conn: Connection, match_id: UUID) -> Match:
    row = conn.execute(text("""
        SELECT m.*,r.required_blood_group,d.blood_group AS donor_blood_group
        FROM request_donor_matches m JOIN blood_requests r ON r.id=m.request_id
        JOIN donor_profiles d ON d.id=m.donor_profile_id WHERE m.id=:id
    """), {"id": match_id}).mappings().one()
    return Match(**row)


def create(engine: Engine, actor: Principal, request_id: UUID, donor_id: UUID) -> Match:
    with engine.begin() as conn:
        request_scope(conn, actor, request_id, True)
        if not conn.execute(text("""
            SELECT 1 FROM donor_profiles WHERE id=:id AND is_active FOR SHARE
        """),
                            {"id": donor_id}).scalar_one_or_none():
            raise ServiceError(404, "Donor not found")
        row = conn.execute(text("""
            INSERT INTO request_donor_matches(request_id,donor_profile_id,arranged_by_user_id)
            VALUES (:request,:donor,:actor) RETURNING *
        """), {"request": request_id, "donor": donor_id, "actor": actor.user_id}).mappings().one()
        record_event(conn, actor, row, None)
        return present(conn, row["id"])


def update(engine: Engine, actor: Principal, request_id: UUID, match_id: UUID,
           data: MatchUpdate) -> Match:
    with engine.begin() as conn:
        request_scope(conn, actor, request_id, True)
        row = conn.execute(text("""
            SELECT * FROM request_donor_matches WHERE id=:id AND request_id=:request FOR UPDATE
        """), {"id": match_id, "request": request_id}).mappings().first()
        if row is None:
            raise ServiceError(404, "Match not found")
        if row["version"] != data.version or row["match_status"] == data.status:
            raise ServiceError(409, "Match version/state conflict")
        if data.status not in MATCH_TRANSITIONS.get(row["match_status"], set()):
            raise ServiceError(422, "Invalid match transition")
        changed = conn.execute(text("""
            UPDATE request_donor_matches SET match_status=:status WHERE id=:id RETURNING *
        """), {"id": match_id, "status": data.status}).mappings().one()
        record_event(conn, actor, changed, row["match_status"])
        return present(conn, match_id)


def listing(engine: Engine, actor: Principal, request_id: UUID,
            limit: int, offset: int) -> MatchPage:
    with engine.connect() as conn:
        request_scope(conn, actor, request_id, False)
        ids = conn.execute(text("""
            SELECT id FROM request_donor_matches WHERE request_id=:request
            ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset
        """), {"request": request_id, "limit": limit, "offset": offset}).scalars()
        return MatchPage(items=[present(conn, i) for i in ids], limit=limit, offset=offset)


def history(engine: Engine, actor: Principal, request_id: UUID, match_id: UUID,
            limit: int, offset: int) -> list[MatchEvent]:
    with engine.connect() as conn:
        request_scope(conn, actor, request_id, False)
        if not conn.execute(text("""
            SELECT 1 FROM request_donor_matches WHERE id=:id AND request_id=:request
        """), {"id": match_id, "request": request_id}).scalar_one_or_none():
            raise ServiceError(404, "Match not found")
        rows = conn.execute(text("""
            SELECT * FROM match_activity WHERE match_id=:id
            ORDER BY id DESC LIMIT :limit OFFSET :offset
        """), {"id": match_id, "limit": limit, "offset": offset}).mappings()
        return [MatchEvent(**r) for r in rows]
