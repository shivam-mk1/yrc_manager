from datetime import UTC, datetime

from sqlalchemy import text

from yrc.core import operations as op
from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.events.contracts import (
    Allocation,
    AllocationPage,
    Event,
    EventActivity,
    EventActivityPage,
    EventPage,
    EventReport,
    Registration,
    RegistrationPage,
)
from yrc.modules.notifications.emitter import emit

EVENT_TRANSITIONS = {
    "PLANNED": {"REGISTRATION_OPEN", "CANCELLED"},
    "REGISTRATION_OPEN": {"REGISTRATION_CLOSED", "CANCELLED"},
    "REGISTRATION_CLOSED": {"ONGOING", "CANCELLED"},
    "ONGOING": {"COMPLETED", "CANCELLED"},
}
REG_TRANSITIONS = {
    "REGISTERED": {"SELECTED", "WAITLISTED", "REJECTED", "CANCELLED"},
    "WAITLISTED": {"SELECTED", "REJECTED", "CANCELLED"},
    "SELECTED": {"ATTENDED", "CANCELLED"},
}
ALLOC_TRANSITIONS = {
    "ASSIGNED": {"ACCEPTED", "DECLINED", "CANCELLED"},
    "ACCEPTED": {"COMPLETED", "CANCELLED"},
}


def row(conn, actor, event_id, *, manage=False, lock=False, permission=None):
    permission = permission or ("events.manage" if manage else "events.view")
    op.require(actor, permission)
    found = (
        conn.execute(
            text("SELECT * FROM events WHERE id=:id" + (" FOR UPDATE" if lock else "")),
            {"id": event_id},
        )
        .mappings()
        .first()
    )
    if found is None or found["domain_id"] is None:
        raise ServiceError(404, "Event not found")
    op.domain(conn, actor, found["domain_id"], permission, manager=manage)
    return found


def log(conn, actor, event, subject, kind, action, old=None):
    conn.execute(
        text("""INSERT INTO event_activity(event_id,actor_user_id,subject_type,
      subject_id,event_type,old_status,new_status,version)
      VALUES (:event,:actor,:kind,:subject,:action,:old,:new,:version)"""),
        {
            "event": event["id"],
            "actor": actor.user_id,
            "kind": kind,
            "subject": subject["id"],
            "action": action,
            "old": old,
            "new": subject["status"],
            "version": subject["version"],
        },
    )
    append_audit(
        conn,
        actor.user_id,
        "events." + action.lower(),
        kind.lower(),
        subject["id"],
        {"event_id": str(event["id"]), "version": subject["version"]},
    )


def create(engine, actor, data):
    with engine.begin() as conn:
        op.domain(conn, actor, data.domain_id, "events.manage")
        saved = (
            conn.execute(
                text("""INSERT INTO events(domain_id,title,event_type,description,
          venue,starts_at,ends_at,registration_opens_at,registration_closes_at,
          volunteer_target,donor_target,created_by_user_id)
          VALUES (:domain_id,:title,:event_type,:description,:venue,:starts_at,:ends_at,
          :registration_opens_at,:registration_closes_at,:volunteer_target,:donor_target,:actor)
          RETURNING *"""),
                {**data.model_dump(), "actor": actor.user_id},
            )
            .mappings()
            .one()
        )
        log(conn, actor, saved, saved, "EVENT", "CREATED")
        return Event(**saved)


def listing(engine, actor, domain_id, limit, offset, status=None, starts=None, ends=None):
    if starts and ends and ends <= starts:
        raise ServiceError(422, "Invalid date interval")
    with engine.connect() as conn:
        op.domain(conn, actor, domain_id, "events.view", manager=False)
        rows = conn.execute(
            text("""SELECT * FROM events WHERE domain_id=:domain
          AND (CAST(:status AS text) IS NULL OR status=:status)
          AND (CAST(:starts AS timestamptz) IS NULL OR starts_at>=:starts)
          AND (CAST(:ends AS timestamptz) IS NULL OR starts_at<:ends)
          ORDER BY starts_at DESC,id LIMIT :limit OFFSET :offset"""),
            {
                "domain": domain_id,
                "status": status,
                "starts": starts,
                "ends": ends,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return EventPage(items=[Event(**r) for r in rows], limit=limit, offset=offset)


def detail(engine, actor, event_id):
    with engine.connect() as conn:
        return Event(**row(conn, actor, event_id))


def update(engine, actor, event_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, event_id, manage=True, lock=True)
        op.version(old, data.version)
        if old["status"] not in {"PLANNED", "REGISTRATION_OPEN", "REGISTRATION_CLOSED"}:
            raise ServiceError(409, "Event details are closed")
        # Shift changes cannot invalidate existing allocation history.
        if (data.starts_at, data.ends_at) != (old["starts_at"], old["ends_at"]) and conn.execute(
            text("SELECT 1 FROM event_allocations WHERE event_id=:id LIMIT 1"), {"id": event_id}
        ).scalar_one_or_none():
            raise ServiceError(409, "Allocated event times cannot change")
        for kind, cap in [("VOLUNTEER", data.volunteer_target), ("DONOR", data.donor_target)]:
            if cap is not None and reserved(conn, event_id, kind) >= cap + 1:
                raise ServiceError(409, "Capacity below reserved registrations")
        saved = (
            conn.execute(
                text("""UPDATE events SET title=:title,event_type=:event_type,
          description=:description,venue=:venue,starts_at=:starts_at,ends_at=:ends_at,
          registration_opens_at=:registration_opens_at,registration_closes_at=:registration_closes_at,
          volunteer_target=:volunteer_target,donor_target=:donor_target
          WHERE id=:id RETURNING *"""),
                {**data.model_dump(), "id": event_id},
            )
            .mappings()
            .one()
        )
        log(conn, actor, saved, saved, "EVENT", "UPDATED", old["status"])
        return Event(**saved)


def cancel_allocations(conn, actor, event, registration_id=None):
    rows = (
        conn.execute(
            text("""SELECT * FROM event_allocations WHERE event_id=:id
       AND (CAST(:registration AS uuid) IS NULL OR registration_id=:registration)
       AND status IN ('ASSIGNED','ACCEPTED') ORDER BY user_id,id FOR UPDATE"""),
            {"id": event["id"], "registration": registration_id},
        )
        .mappings()
        .all()
    )
    for old in rows:
        saved = (
            conn.execute(
                text("UPDATE event_allocations SET status='CANCELLED' WHERE id=:id RETURNING *"),
                {"id": old["id"]},
            )
            .mappings()
            .one()
        )
        log(conn, actor, event, saved, "ALLOCATION", "CANCELLED", old["status"])
        emit(
            conn,
            saved["user_id"],
            "EVENT_ALLOCATED",
            event["id"],
            f"allocation:{saved['id']}:{saved['version']}",
        )


def transition(engine, actor, event_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, event_id, manage=True, lock=True)
        op.version(old, data.version)
        if data.status not in EVENT_TRANSITIONS.get(old["status"], set()):
            raise ServiceError(422, "Invalid event transition")
        if data.status == "CANCELLED" and len((data.reason or "").strip()) < 8:
            raise ServiceError(422, "Meaningful cancellation reason required")
        saved = (
            conn.execute(
                text("""UPDATE events SET status=:status,cancellation_reason=:reason
          WHERE id=:id RETURNING *"""),
                {
                    "id": event_id,
                    "status": data.status,
                    "reason": data.reason.strip() if data.status == "CANCELLED" else None,
                },
            )
            .mappings()
            .one()
        )
        log(conn, actor, saved, saved, "EVENT", "STATE_CHANGED", old["status"])
        if data.status == "CANCELLED":
            cancel_allocations(conn, actor, saved)
            regs = (
                conn.execute(
                    text("""SELECT * FROM event_registrations WHERE event_id=:id
               AND status IN ('REGISTERED','SELECTED','WAITLISTED') ORDER BY id FOR UPDATE"""),
                    {"id": event_id},
                )
                .mappings()
                .all()
            )
            for reg in regs:
                updated = (
                    conn.execute(
                        text(
                            "UPDATE event_registrations SET status='CANCELLED' "
                            "WHERE id=:id RETURNING *"
                        ),
                        {"id": reg["id"]},
                    )
                    .mappings()
                    .one()
                )
                log(conn, actor, saved, updated, "REGISTRATION", "CANCELLED", reg["status"])
        return Event(**saved)


def reserved(conn, event_id, kind, exclude=None):
    return conn.execute(
        text("""SELECT COUNT(*) FROM event_registrations WHERE event_id=:event
      AND registration_type=:kind AND status IN ('REGISTERED','SELECTED','ATTENDED')
      AND (CAST(:exclude AS uuid) IS NULL OR id<>:exclude)"""),
        {"event": event_id, "kind": kind, "exclude": exclude},
    ).scalar_one()


def register(engine, actor, event_id, data):
    manager = actor.can("events.manage")
    if not manager:
        op.require(actor, "events.register")
    with engine.begin() as conn:
        event = row(conn, actor, event_id, manage=manager, lock=True)
        now = datetime.now(UTC)
        if event["status"] != "REGISTRATION_OPEN" or not (
            event["registration_opens_at"] <= now < event["registration_closes_at"]
        ):
            raise ServiceError(409, "Registration is closed")
        user, donor = None, None
        if data.registration_type == "VOLUNTEER":
            if data.donor_profile_id:
                raise ServiceError(422, "Unexpected donor identity")
            user = data.user_id if manager else actor.user_id
            if data.user_id and not manager and data.user_id != actor.user_id:
                raise ServiceError(403, "Cannot register another member")
            if user is None:
                raise ServiceError(422, "Volunteer target required")
            op.volunteer(conn, user, event["domain_id"])
        else:
            op.require(actor, "events.manage")
            op.require(actor, "donor.manage")
            if data.user_id or data.donor_profile_id is None:
                raise ServiceError(422, "Donor target required")
            profile = (
                conn.execute(
                    text("SELECT * FROM donor_profiles WHERE id=:id AND is_active"),
                    {"id": data.donor_profile_id},
                )
                .mappings()
                .first()
            )
            if profile is None or not actor.manages_domain(profile["domain_id"]):
                raise ServiceError(404, "Donor not found")
            donor = profile["id"]
        if conn.execute(
            text("""SELECT 1 FROM event_registrations WHERE event_id=:event
           AND (user_id=:user OR donor_profile_id=:donor)"""),
            {"event": event_id, "user": user, "donor": donor},
        ).scalar_one_or_none():
            raise ServiceError(409, "Already registered")
        cap = event["volunteer_target"] if user else event["donor_target"]
        state = (
            "WAITLISTED"
            if cap is not None and reserved(conn, event_id, data.registration_type) >= cap
            else "REGISTERED"
        )
        saved = (
            conn.execute(
                text("""INSERT INTO event_registrations(event_id,user_id,donor_profile_id,
           registration_type,status,registered_by_user_id)
           VALUES (:event,:user,:donor,:kind,:status,
           :actor) RETURNING *"""),
                {
                    "event": event_id,
                    "user": user,
                    "donor": donor,
                    "kind": data.registration_type,
                    "status": state,
                    "actor": actor.user_id,
                },
            )
            .mappings()
            .one()
        )
        log(conn, actor, event, saved, "REGISTRATION", "REGISTERED")
        return Registration(**saved)


def registrations(engine, actor, event_id, limit, offset):
    manager = actor.can("events.manage")
    with engine.connect() as conn:
        event = row(conn, actor, event_id)
        rows = conn.execute(
            text("""SELECT * FROM event_registrations WHERE event_id=:event
          AND (:manager OR user_id=:user) ORDER BY registered_at,id LIMIT :limit OFFSET :offset"""),
            {
                "event": event_id,
                "manager": manager and actor.manages_domain(event["domain_id"]),
                "user": actor.user_id,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return RegistrationPage(items=[Registration(**r) for r in rows], limit=limit, offset=offset)


def change_registration(engine, actor, event_id, registration_id, data):
    manager = actor.can("events.manage")
    if not manager:
        op.require(actor, "events.register")
    with engine.begin() as conn:
        event = row(conn, actor, event_id, manage=manager, lock=True)
        old = (
            conn.execute(
                text(
                    "SELECT * FROM event_registrations WHERE id=:id AND event_id=:event FOR UPDATE"
                ),
                {"id": registration_id, "event": event_id},
            )
            .mappings()
            .first()
        )
        if old is None or not manager and old["user_id"] != actor.user_id:
            raise ServiceError(404, "Registration not found")
        op.version(old, data.version)
        if not manager and data.status != "CANCELLED":
            raise ServiceError(403, "Manager permission required")
        if data.status not in REG_TRANSITIONS.get(old["status"], set()):
            raise ServiceError(422, "Invalid registration transition")
        if data.status == "ATTENDED" and event["status"] not in {"ONGOING", "COMPLETED"}:
            raise ServiceError(409, "Event has not started")
        if data.status == "SELECTED":
            cap = event["volunteer_target"] if old["user_id"] else event["donor_target"]
            if (
                cap is not None
                and reserved(conn, event_id, old["registration_type"], old["id"]) >= cap
            ):
                raise ServiceError(409, "Registration capacity exceeded")
        saved = (
            conn.execute(
                text("UPDATE event_registrations SET status=:status WHERE id=:id RETURNING *"),
                {"id": registration_id, "status": data.status},
            )
            .mappings()
            .one()
        )
        log(conn, actor, event, saved, "REGISTRATION", "STATE_CHANGED", old["status"])
        if data.status == "CANCELLED":
            cancel_allocations(conn, actor, event, registration_id)
        return Registration(**saved)


def allocate(engine, actor, event_id, data):
    with engine.begin() as conn:
        event = row(conn, actor, event_id, manage=True, lock=True)
        reg = (
            conn.execute(
                text("""SELECT * FROM event_registrations WHERE id=:id AND event_id=:event
          AND registration_type='VOLUNTEER' AND status='SELECTED' FOR UPDATE"""),
                {"id": data.registration_id, "event": event_id},
            )
            .mappings()
            .first()
        )
        if reg is None:
            raise ServiceError(422, "Selected volunteer registration required")
        conn.execute(
            text("SELECT id FROM users WHERE id=:id FOR UPDATE"), {"id": reg["user_id"]}
        ).scalar_one()
        op.volunteer(conn, reg["user_id"], event["domain_id"])
        if (
            event["status"] in {"CANCELLED", "COMPLETED"}
            or data.starts_at < event["starts_at"]
            or data.ends_at > event["ends_at"]
        ):
            raise ServiceError(422, "Invalid event allocation interval/state")
        if conn.execute(
            text("""SELECT 1 FROM event_allocations WHERE user_id=:user
           AND status IN ('ASSIGNED','ACCEPTED') AND tstzrange(starts_at,ends_at,'[)') &&
             tstzrange(:starts,:ends,'[)') LIMIT 1"""),
            {"user": reg["user_id"], "starts": data.starts_at, "ends": data.ends_at},
        ).scalar_one_or_none():
            raise ServiceError(409, "Volunteer already allocated during shift")
        saved = (
            conn.execute(
                text("""INSERT INTO event_allocations(event_id,registration_id,user_id,
          responsibility,starts_at,ends_at,assigned_by_user_id) VALUES (:event,:registration,:user,
          :responsibility,:starts,:ends,:actor) RETURNING *"""),
                {
                    "event": event_id,
                    "registration": data.registration_id,
                    "user": reg["user_id"],
                    "responsibility": data.responsibility,
                    "starts": data.starts_at,
                    "ends": data.ends_at,
                    "actor": actor.user_id,
                },
            )
            .mappings()
            .one()
        )
        log(conn, actor, event, saved, "ALLOCATION", "ALLOCATED")
        emit(conn, saved["user_id"], "EVENT_ALLOCATED", event_id, f"allocation:{saved['id']}:1")
        return Allocation(**saved)


def allocations(engine, actor, event_id, limit, offset):
    with engine.connect() as conn:
        event = row(conn, actor, event_id)
        rows = conn.execute(
            text("""SELECT * FROM event_allocations WHERE event_id=:event
          AND (:manager OR user_id=:user) ORDER BY starts_at,id LIMIT :limit OFFSET :offset"""),
            {
                "event": event_id,
                "manager": actor.can("events.manage") and actor.manages_domain(event["domain_id"]),
                "user": actor.user_id,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return AllocationPage(items=[Allocation(**r) for r in rows], limit=limit, offset=offset)


def change_allocation(engine, actor, event_id, allocation_id, data):
    manager = actor.can("events.manage")
    if not manager:
        op.require(actor, "events.allocations.respond")
    with engine.begin() as conn:
        event = row(conn, actor, event_id, manage=manager, lock=True)
        old = (
            conn.execute(
                text("SELECT * FROM event_allocations WHERE id=:id AND event_id=:event FOR UPDATE"),
                {"id": allocation_id, "event": event_id},
            )
            .mappings()
            .first()
        )
        if old is None or not manager and old["user_id"] != actor.user_id:
            raise ServiceError(404, "Allocation not found")
        op.version(old, data.version)
        if (
            manager
            and data.status not in {"CANCELLED", "COMPLETED"}
            or not manager
            and data.status not in {"ACCEPTED", "DECLINED", "COMPLETED"}
        ):
            raise ServiceError(403, "Operation is not permitted")
        if data.status not in ALLOC_TRANSITIONS.get(old["status"], set()):
            raise ServiceError(422, "Invalid allocation transition")
        saved = (
            conn.execute(
                text("UPDATE event_allocations SET status=:status WHERE id=:id RETURNING *"),
                {"status": data.status, "id": allocation_id},
            )
            .mappings()
            .one()
        )
        log(conn, actor, event, saved, "ALLOCATION", "STATE_CHANGED", old["status"])
        return Allocation(**saved)


def history(engine, actor, event_id, limit, offset):
    with engine.connect() as conn:
        row(conn, actor, event_id, manage=True)
        rows = conn.execute(
            text(
                "SELECT * FROM event_activity WHERE event_id=:id ORDER BY id DESC "
                "LIMIT :limit OFFSET :offset"
            ),
            {"id": event_id, "limit": limit, "offset": offset},
        ).mappings()
        return EventActivityPage(
            items=[EventActivity(**r) for r in rows], limit=limit, offset=offset
        )


def report(engine, actor, event_id):
    with engine.connect() as conn:
        row(conn, actor, event_id, manage=True, permission="reports.view")
        regs = conn.execute(
            text(
                "SELECT status,COUNT(*) FROM event_registrations WHERE event_id=:id GROUP BY status"
            ),
            {"id": event_id},
        )
        regcounts = dict(regs.tuples().all())
        allocations = conn.execute(
            text(
                "SELECT status,COUNT(*) FROM event_allocations WHERE event_id=:id GROUP BY status"
            ),
            {"id": event_id},
        )
        alloccounts = dict(allocations.tuples().all())
        tasks = conn.execute(
            text("SELECT status,COUNT(*) FROM tasks WHERE event_id=:id GROUP BY status"),
            {"id": event_id},
        )
        return EventReport(
            registrations=regcounts, allocations=alloccounts, tasks=dict(tasks.tuples().all())
        )
