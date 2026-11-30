from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import Connection, Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.audit.repository import append_audit
from yrc.modules.donations import matching
from yrc.modules.donations.contracts import (
    DonationCreate,
    DonationDetail,
    DonationPage,
    DonationSummary,
    GoodiesEvent,
    GoodiesOverride,
)
from yrc.modules.donors import repository as donors
from yrc.modules.donors.contracts import DonorIdentity, SelfProfile
from yrc.modules.donors.intervals import TRACKING_LABEL, add_calendar_months
from yrc.modules.donors.policy import donation_access, donor_access, manages, require
from yrc.modules.requests.policy import sensitive_access


def get_row(conn: Connection, donation_id: UUID, lock=False):
    query = "SELECT * FROM donations WHERE id=:id" + (" FOR UPDATE" if lock else "")
    row = conn.execute(text(query), {"id": donation_id}).mappings().first()
    if row is None:
        raise ServiceError(404, "Donation not found")
    return row


def present(row, actor: Principal) -> DonationSummary:
    values = {k: row[k] for k in DonationSummary.model_fields if k in row}
    permitted = row["recorded_by_user_id"] == actor.user_id \
        or row["self_donor_user_id"] == actor.user_id \
        or (actor.can("goodies.view") and manages(actor, row["domain_id"]))
    values["goodies_status"] = row["goodies_status"] if permitted else None
    months = row["interval_months_applied"]
    values["estimated_next_date"] = add_calendar_months(row["donation_date"], months) \
        if months and row["interval_category_snapshot"] != "UNSPECIFIED" else None
    return DonationSummary(**values, tracking_label=TRACKING_LABEL)


def detail(row, actor: Principal) -> DonationDetail:
    return DonationDetail(**present(row, actor).model_dump(), **{
        k: row[k] for k in DonationDetail.model_fields if k not in DonationSummary.model_fields
    })


def self_profile(conn: Connection, actor: Principal, profile: SelfProfile | None, domain_id: UUID):
    donors.identity_lock(conn)
    person = conn.execute(text("""
        SELECT p.* FROM people p JOIN users u ON u.person_id=p.id WHERE u.id=:user FOR UPDATE OF p,u
    """), {"user": actor.user_id}).mappings().one()
    donor_id = conn.execute(text("SELECT id FROM donor_profiles WHERE person_id=:id"),
                            {"id": person["id"]}).scalar_one_or_none()
    if donor_id is None:
        if profile is None:
            raise ServiceError(422, "Explicit self blood group and interval category required")
        donor_id = conn.execute(text("""
            INSERT INTO donor_profiles(person_id,blood_group,interval_category,
                domain_id,created_by_user_id)
            VALUES (:person,:group,:category,:domain,:actor) RETURNING id
        """), {"person": person["id"], "group": profile.blood_group,
               "category": profile.interval_category, "domain": domain_id,
               "actor": actor.user_id}).scalar_one()
    else:
        existing = donors.get_donor(conn, donor_id, lock=True)
        if not existing["is_active"]:
            raise ServiceError(409, "Donor profile is inactive")
        if profile:
            conn.execute(text("""
                UPDATE donor_profiles SET blood_group=:group,interval_category=:category
                WHERE id=:id
            """), {"id": donor_id, "group": profile.blood_group,
                   "category": profile.interval_category})
    row = donors.get_donor(conn, donor_id)
    # Validate account data, but snapshots use the authoritative stored person values.
    try:
        DonorIdentity(**{k: row[k] for k in DonorIdentity.model_fields})
    except ValidationError as exc:
        raise ServiceError(
            422, "Member identity is incomplete; profile correction required",
        ) from exc
    if profile:
        append_audit(conn, actor.user_id, "donor.self_profile", "donor", donor_id)
    return row


def goodies_event(conn: Connection, actor: Principal, row, previous=None, reason=None) -> None:
    kind = "RECORDED" if previous is None else (
        "OVERRIDE" if row["goodies_status"] == "PENDING" else "PROVIDED"
    )
    event_id = conn.execute(text("""
        INSERT INTO goodies_events(donation_id,actor_user_id,event_type,old_status,new_status,
            previous_provider_id,previous_provided_at,provider_id,provided_at,reason,version)
        VALUES (:id,:actor,:event,:old,:new,:old_provider,:old_time,
            :provider,:time,:reason,:version)
        RETURNING id
    """), {"id": row["id"], "actor": actor.user_id, "event": kind,
           "old": previous["goodies_status"] if previous else None, "new": row["goodies_status"],
           "old_provider": previous["goodies_provided_by_user_id"] if previous else None,
           "old_time": previous["goodies_provided_at"] if previous else None,
           "provider": row["goodies_provided_by_user_id"], "time": row["goodies_provided_at"],
           "reason": reason, "version": row["goodies_version"]}).scalar_one()
    if previous:
        append_audit(conn, actor.user_id, f"goodies.{kind.lower()}", "donation", row["id"],
                     {"event_id": event_id, "old_status": previous["goodies_status"],
                      "new_status": row["goodies_status"]})


def create(engine: Engine, actor: Principal, data: DonationCreate) -> DonationDetail:
    require(actor, "donation.record")
    with engine.begin() as conn:
        match = None
        if data.request_id:
            request = conn.execute(text("SELECT * FROM blood_requests WHERE id=:id FOR UPDATE"),
                                   {"id": data.request_id}).mappings().first()
            if request is None or not sensitive_access(conn, actor, request):
                raise ServiceError(404, "Request not found")
            domain = request["domain_id"]
            if data.domain_id and data.domain_id != domain:
                raise ServiceError(422, "Request/domain mismatch")
            if data.request_donor_match_id:
                match = conn.execute(text("""
                    SELECT * FROM request_donor_matches WHERE id=:id AND request_id=:request
                    FOR UPDATE
                """), {"id": data.request_donor_match_id,
                       "request": data.request_id}).mappings().first()
                if match is None:
                    raise ServiceError(404, "Match not found")
                if match["match_status"] != "CONFIRMED":
                    raise ServiceError(409, "Only a confirmed match can complete")
        else:
            domain = data.domain_id
            if domain not in actor.domain_ids and not manages(actor, domain):
                raise ServiceError(404, "Domain not found")
        if not conn.execute(text("SELECT 1 FROM domains WHERE id=:id AND is_active"),
                            {"id": domain}).scalar_one_or_none():
            raise ServiceError(404, "Domain not found")
        if data.donation_type == "SELF":
            donor = self_profile(conn, actor, data.self_profile, domain)
        else:
            donor = donors.resolve_profile(conn, data.donor, data.person_id,
                                           data.donor_profile_id, domain, actor.user_id)
            arranger_person = conn.execute(text("""
                SELECT person_id FROM users WHERE id=:actor FOR SHARE
            """), {"actor": actor.user_id}).scalar_one()
            if donor["person_id"] == arranger_person:
                raise ServiceError(422, "Use SELF when the donor is the authenticated member")
        if match and donor["id"] != match["donor_profile_id"]:
            raise ServiceError(422, "Donation donor does not match request donor")
        rule = conn.execute(text("""
            SELECT interval_months FROM donation_interval_rules
            WHERE interval_category=:category AND is_active FOR SHARE
        """), {"category": donor["interval_category"]}).first()
        if rule is None or (donor["interval_category"] == "UNSPECIFIED") != (rule[0] is None):
            raise ServiceError(503, "Active organizational interval rule is not configured")
        values = {"donor": donor["id"], "request": data.request_id,
                  "match": data.request_donor_match_id,
                  "type": data.donation_type, "actor": actor.user_id, "date": data.donation_date,
                  "units": data.units_donated, "domain": domain, "retry": data.idempotency_key,
                  "self": actor.user_id if data.donation_type == "SELF" else None,
                  "arranger": actor.user_id if data.donation_type == "ARRANGED" else None,
                  "name": donor["full_name"], "group": donor["blood_group"],
                  "student": donor["is_student"], "roll": donor["roll_number"],
                  "email": donor["email"], "phone": donor["phone"],
                  "category": donor["interval_category"], "months": rule[0]}
        row = conn.execute(text("""
            INSERT INTO donations(donor_profile_id,request_id,request_donor_match_id,donation_type,
                recorded_by_user_id,self_donor_user_id,arranged_by_user_id,donation_date,units_donated,
                domain_id,idempotency_key,donor_name_snapshot,blood_group_snapshot,is_student_snapshot,
                roll_number_snapshot,email_snapshot,phone_snapshot,interval_category_snapshot,
                interval_months_applied)
            VALUES (:donor,:request,:match,:type,:actor,:self,:arranger,:date,:units,:domain,:retry,
                :name,:group,:student,:roll,:email,:phone,:category,:months) RETURNING *
        """), values).mappings().one()
        if match:
            changed = conn.execute(text("""
                UPDATE request_donor_matches SET match_status='DONATED' WHERE id=:id RETURNING *
            """), {"id": match["id"]}).mappings().one()
            matching.record_event(conn, actor, changed, "CONFIRMED")
        goodies_event(conn, actor, row)
        append_audit(conn, actor.user_id, "donation.create", "donation", row["id"])
        return detail(row, actor)


def get(engine: Engine, actor: Principal, donation_id: UUID) -> DonationDetail:
    with engine.begin() as conn:
        row = get_row(conn, donation_id)
        if not donation_access(actor, row):
            raise ServiceError(404, "Donation not found")
        append_audit(conn, actor.user_id, "donation.read", "donation", donation_id)
        return detail(row, actor)


def listing(engine: Engine, actor: Principal, limit: int, offset: int) -> DonationPage:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT * FROM donations WHERE recorded_by_user_id=:actor OR self_donor_user_id=:actor
              OR (:manage AND (:global OR domain_id=ANY(CAST(:domains AS uuid[]))))
            ORDER BY donation_date DESC,created_at DESC,id DESC LIMIT :limit OFFSET :offset
        """), {"actor": actor.user_id, "manage": actor.can("donor.manage") or (
            actor.can("request.manage") and actor.can("request.view")),
            "global": manages(actor, None), "domains": list(actor.domain_ids),
            "limit": limit, "offset": offset}).mappings()
        return DonationPage(items=[present(r, actor) for r in rows], limit=limit, offset=offset)


def donor_history(engine: Engine, actor: Principal, donor_id: UUID, request_id: UUID | None,
                  limit: int, offset: int) -> DonationPage:
    require(actor, "donor.view")
    with engine.connect() as conn:
        donor = donors.get_donor(conn, donor_id)
        if not donor_access(conn, actor, donor, request_id):
            raise ServiceError(404, "Donor not found")
        restricted = not donor_access(conn, actor, donor, None)
        rows = conn.execute(text("""
            SELECT * FROM donations WHERE donor_profile_id=:donor
              AND (NOT :restricted OR request_id=:request)
            ORDER BY donation_date DESC,created_at DESC,id DESC LIMIT :limit OFFSET :offset
        """), {"donor": donor_id, "restricted": restricted, "request": request_id,
               "limit": limit, "offset": offset}).mappings()
        return DonationPage(items=[present(r, actor) for r in rows], limit=limit, offset=offset)


def history(engine: Engine, actor: Principal, donation_id: UUID, limit: int, offset: int):
    with engine.connect() as conn:
        row = get_row(conn, donation_id)
        permitted = donation_access(actor, row) or (
            actor.can("goodies.view") and manages(actor, row["domain_id"]))
        if not permitted:
            raise ServiceError(404, "Donation not found")
        events = conn.execute(text("""
            SELECT * FROM goodies_events WHERE donation_id=:id
            ORDER BY id DESC LIMIT :limit OFFSET :offset
        """), {"id": donation_id, "limit": limit, "offset": offset}).mappings()
        return [GoodiesEvent(**{**r, "reason": r["reason"] if actor.can("goodies.view") else None})
                for r in events]


def provide(engine: Engine, actor: Principal, donation_id: UUID) -> GoodiesEvent:
    require(actor, "goodies.view")
    require(actor, "goodies.mark_provided")
    with engine.begin() as conn:
        before = get_row(conn, donation_id, lock=True)
        if not manages(actor, before["domain_id"]):
            raise ServiceError(404, "Donation not found")
        if before["goodies_status"] != "PENDING":
            raise ServiceError(409, "Goodies already provided")
        row = conn.execute(text("""
            UPDATE donations SET goodies_status='PROVIDED',goodies_provided_by_user_id=:actor,
                goodies_provided_at=NOW() WHERE id=:id AND goodies_status='PENDING' RETURNING *
        """), {"id": donation_id, "actor": actor.user_id}).mappings().one()
        goodies_event(conn, actor, row, before)
        event = conn.execute(text("""
            SELECT * FROM goodies_events WHERE donation_id=:id AND version=:v
        """),
                             {"id": donation_id, "v": row["goodies_version"]}).mappings().one()
        return GoodiesEvent(**event)


def override(engine: Engine, actor: Principal, donation_id: UUID,
             data: GoodiesOverride) -> GoodiesEvent:
    require(actor, "goodies.view")
    require(actor, "goodies.override")
    with engine.begin() as conn:
        before = get_row(conn, donation_id, lock=True)
        if not manages(actor, before["domain_id"]):
            raise ServiceError(404, "Donation not found")
        if before["goodies_status"] != "PROVIDED" or before["goodies_version"] != data.version:
            raise ServiceError(409, "Goodies correction version/state conflict")
        row = conn.execute(text("""
            UPDATE donations SET goodies_status='PENDING',goodies_provided_by_user_id=NULL,
                goodies_provided_at=NULL WHERE id=:id RETURNING *
        """), {"id": donation_id}).mappings().one()
        goodies_event(conn, actor, row, before, data.reason)
        event = conn.execute(text("""
            SELECT * FROM goodies_events WHERE donation_id=:id AND version=:v
        """),
                             {"id": donation_id, "v": row["goodies_version"]}).mappings().one()
        return GoodiesEvent(**event)
