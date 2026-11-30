from datetime import UTC, datetime

from sqlalchemy import text

from yrc.core import operations as op
from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.meetings import repository as repo
from yrc.modules.meetings.contracts import (
    Absence,
    AbsenceHistory,
    AbsenceHistoryPage,
    AbsencePage,
    Activity,
    ActivityPage,
    Attendance,
    AttendanceHistory,
    AttendanceHistoryPage,
    AttendancePage,
    Meeting,
    MeetingPage,
    MeetingReport,
    Recipient,
    RecipientPage,
)
from yrc.modules.notifications.emitter import emit, emit_snapshot


def manager(actor, meeting, permission="meetings.manage"):
    return actor.can(permission) and actor.manages_domain(meeting["domain_id"])


def row(conn, actor, meeting_id, permission="meetings.view", manage=False, lock=False):
    op.require(actor, permission)
    found = (
        conn.execute(
            text("SELECT * FROM meetings WHERE id=:id" + (" FOR UPDATE" if lock else "")),
            {"id": meeting_id},
        )
        .mappings()
        .first()
    )
    if found is None or found["domain_id"] is None:
        raise ServiceError(404, "Meeting not found")
    if manage:
        op.domain(conn, actor, found["domain_id"], permission)
    elif (
        not manager(actor, found)
        and not conn.execute(
            text("SELECT 1 FROM meeting_recipients WHERE meeting_id=:id AND user_id=:user"),
            {"id": meeting_id, "user": actor.user_id},
        ).scalar_one_or_none()
    ):
        raise ServiceError(404, "Meeting not found")
    return found


def log(conn, actor, meeting, event, old=None, previous=None, reason=None, fields=None):
    conn.execute(
        text("""INSERT INTO meeting_activity(meeting_id,actor_user_id,event_type,
      old_status,new_status,version,change_reason,changed_fields,previous_starts_at,
      previous_ends_at,starts_at,ends_at) VALUES (:id,:actor,:event,:old,:new,:version,
      :reason,:fields,:old_start,:old_end,:start,:end)"""),
        {
            "id": meeting["id"],
            "actor": actor.user_id,
            "event": event,
            "old": old,
            "new": meeting["status"],
            "version": meeting["version"],
            "reason": reason,
            "fields": fields or [],
            "old_start": previous["starts_at"] if previous else None,
            "old_end": previous["ends_at"] if previous else None,
            "start": meeting["starts_at"],
            "end": meeting["ends_at"],
        },
    )
    append_audit(
        conn,
        actor.user_id,
        "meetings." + event.lower(),
        "meeting",
        meeting["id"],
        {"version": meeting["version"], "fields": fields or []},
    )


def set_audience(conn, actor, meeting, audience):
    domains = audience.domain_ids or (
        [meeting["domain_id"]] if audience.include_domain_members else []
    )
    for domain in domains:
        op.domain(conn, actor, domain, "meetings.manage")
    if audience.role_ids:
        known = set(
            conn.execute(
                text("SELECT id FROM roles WHERE id=ANY(CAST(:ids AS int[]))"),
                {"ids": audience.role_ids},
            ).scalars()
        )
        if known != set(audience.role_ids):
            raise ServiceError(422, "Unknown audience role")
    if audience.user_ids:
        known = set(
            conn.execute(
                text("""SELECT DISTINCT u.id FROM users u JOIN user_domains ud
          ON ud.user_id=u.id JOIN domains d ON d.id=ud.domain_id WHERE u.is_active AND ud.is_active
          AND d.is_active AND u.id=ANY(CAST(:ids AS uuid[]))
          AND (:global OR ud.domain_id=ANY(CAST(:domains AS uuid[])))"""),
                {
                    "ids": audience.user_ids,
                    "global": actor.manages_domain(None),
                    "domains": list(actor.domain_ids),
                },
            ).scalars()
        )
        if known != set(audience.user_ids):
            raise ServiceError(404, "Audience member not found")
    # Mutable targeting is configuration until scheduling; immutable recipients are separate.
    for table, column, values in [
        ("meeting_audience_domains", "domain_id", domains),
        ("meeting_audience_roles", "role_id", audience.role_ids),
        ("meeting_audience_users", "user_id", audience.user_ids),
    ]:
        conn.execute(text(f"DELETE FROM {table} WHERE meeting_id=:id"), {"id": meeting["id"]})
        if values:
            conn.execute(
                text(f"INSERT INTO {table}(meeting_id,{column}) VALUES (:id,:value)"),
                [{"id": meeting["id"], "value": v} for v in values],
            )


def parameters(data):
    values = data.model_dump(exclude={"audience", "reason"})
    values["meeting_url"] = str(data.meeting_url) if data.meeting_url else None
    return values


def create(engine, actor, data):
    with engine.begin() as conn:
        op.domain(conn, actor, data.domain_id, "meetings.manage")
        meeting = (
            conn.execute(
                text("""INSERT INTO meetings(domain_id,title,description,meeting_mode,
          meeting_url,venue,starts_at,ends_at,is_mandatory,created_by_user_id,include_domain_members)
          VALUES (:domain_id,:title,:description,:meeting_mode,:meeting_url,:venue,:starts_at,
          :ends_at,:is_mandatory,:actor,:include) RETURNING *"""),
                {
                    **parameters(data),
                    "actor": actor.user_id,
                    "include": data.audience.include_domain_members,
                },
            )
            .mappings()
            .one()
        )
        set_audience(conn, actor, meeting, data.audience)
        log(conn, actor, meeting, "CREATED")
        return Meeting(**meeting)


def listing(engine, actor, domain_id, limit, offset, status=None):
    op.require(actor, "meetings.view")
    with engine.connect() as conn:
        manageable = actor.can("meetings.manage") and actor.manages_domain(domain_id)
        rows = conn.execute(
            text("""SELECT m.* FROM meetings m WHERE m.domain_id=:domain
          AND (:manager OR EXISTS(SELECT 1 FROM meeting_recipients r
             WHERE r.meeting_id=m.id AND r.user_id=:user))
          AND (CAST(:status AS text) IS NULL OR status=:status)
          ORDER BY starts_at DESC,id LIMIT :limit OFFSET :offset"""),
            {
                "domain": domain_id,
                "manager": manageable,
                "user": actor.user_id,
                "status": status,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return MeetingPage(items=[Meeting(**m) for m in rows], limit=limit, offset=offset)


def detail(engine, actor, meeting_id):
    with engine.connect() as conn:
        return Meeting(**row(conn, actor, meeting_id))


def update(engine, actor, meeting_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, meeting_id, "meetings.manage", True, True)
        op.version(old, data.version)
        if old["status"] not in {"DRAFT", "SCHEDULED"}:
            raise ServiceError(409, "Meeting is closed")
        if old["status"] == "SCHEDULED" and (
            data.audience is not None
            or data.is_mandatory != old["is_mandatory"]
            or len((data.reason or "").strip()) < 8
        ):
            raise ServiceError(422, "Scheduled correction requires reason and frozen audience")
        if (data.starts_at, data.ends_at) != (old["starts_at"], old["ends_at"]) and conn.execute(
            text("SELECT 1 FROM meeting_attendance WHERE meeting_id=:id LIMIT 1"),
            {"id": meeting_id},
        ).scalar_one_or_none():
            raise ServiceError(409, "Meeting interval with recorded attendance is historical")
        meeting = (
            conn.execute(
                text("""UPDATE meetings SET title=:title,description=:description,
          meeting_mode=:meeting_mode,meeting_url=:meeting_url,venue=:venue,starts_at=:starts_at,
          ends_at=:ends_at,is_mandatory=:is_mandatory,include_domain_members=:include
          WHERE id=:id RETURNING *"""),
                {
                    **parameters(data),
                    "id": meeting_id,
                    "include": data.audience.include_domain_members
                    if data.audience
                    else old["include_domain_members"],
                },
            )
            .mappings()
            .one()
        )
        if data.audience is not None:
            set_audience(conn, actor, meeting, data.audience)
        log(
            conn,
            actor,
            meeting,
            "UPDATED",
            old["status"],
            old,
            data.reason,
            sorted(data.model_fields_set - {"reason", "version"}),
        )
        if old["status"] == "SCHEDULED":
            emit_snapshot(conn, meeting_id, "MEETING_UPDATED", meeting["version"])
        return Meeting(**meeting)


def transition(engine, actor, meeting_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, meeting_id, "meetings.manage", True, True)
        op.version(old, data.version)
        allowed = {"DRAFT": {"SCHEDULED", "CANCELLED"}, "SCHEDULED": {"COMPLETED", "CANCELLED"}}
        if data.status not in allowed.get(old["status"], set()):
            raise ServiceError(422, "Invalid meeting transition")
        if data.status == "CANCELLED" and len((data.reason or "").strip()) < 8:
            raise ServiceError(422, "Meaningful cancellation reason required")
        if data.status == "SCHEDULED":
            if repo.snapshot(conn, meeting_id) == 0:
                raise ServiceError(422, "Meeting has no eligible audience")
        meeting = (
            conn.execute(
                text(
                    "UPDATE meetings SET status=:status,cancellation_reason=:reason "
                    "WHERE id=:id RETURNING *"
                ),
                {
                    "id": meeting_id,
                    "status": data.status,
                    "reason": data.reason.strip() if data.status == "CANCELLED" else None,
                },
            )
            .mappings()
            .one()
        )
        log(conn, actor, meeting, "STATE_CHANGED", old["status"], old, data.reason)
        if data.status == "SCHEDULED":
            emit_snapshot(conn, meeting_id, "MEETING_CREATED")
        elif data.status == "CANCELLED":
            emit_snapshot(conn, meeting_id, "MEETING_UPDATED", meeting["version"])
        return Meeting(**meeting)


def audience(engine, actor, meeting_id, limit, offset):
    with engine.connect() as conn:
        row(conn, actor, meeting_id, "meetings.manage", True)
        rows = conn.execute(
            text(
                "SELECT * FROM meeting_recipients WHERE meeting_id=:id "
                "ORDER BY user_id LIMIT :limit OFFSET :offset"
            ),
            {"id": meeting_id, "limit": limit, "offset": offset},
        ).mappings()
        return RecipientPage(items=[Recipient(**r) for r in rows], limit=limit, offset=offset)


def targeting(engine, actor, meeting_id):
    with engine.connect() as conn:
        row(conn, actor, meeting_id, "meetings.manage", True)
        return repo.targeting(conn, meeting_id)


def write_attendance(conn, actor, meeting, user_id, status, old=None, reason=None):
    params = {"meeting": meeting["id"], "user": user_id, "status": status, "actor": actor.user_id}
    if old:
        saved = (
            conn.execute(
                text("""UPDATE meeting_attendance SET attendance_status=:status,
          marked_by_user_id=:actor,marked_at=NOW() WHERE id=:id RETURNING *"""),
                {**params, "id": old["id"]},
            )
            .mappings()
            .one()
        )
    else:
        saved = (
            conn.execute(
                text("""INSERT INTO meeting_attendance(meeting_id,user_id,
          attendance_status,marked_by_user_id)
          VALUES (:meeting,:user,:status,:actor) RETURNING *"""),
                params,
            )
            .mappings()
            .one()
        )
    conn.execute(
        text("""INSERT INTO attendance_history(attendance_id,actor_user_id,old_status,
      new_status,correction_reason,version) VALUES (:id,:actor,:old,:new,:reason,:version)"""),
        {
            "id": saved["id"],
            "actor": actor.user_id,
            "old": old["attendance_status"] if old else None,
            "new": status,
            "reason": reason,
            "version": saved["version"],
        },
    )
    append_audit(
        conn,
        actor.user_id,
        "meetings.attendance",
        "attendance",
        saved["id"],
        {"meeting_id": str(meeting["id"]), "status": status, "version": saved["version"]},
    )
    return saved


def mark_attendance(engine, actor, meeting_id, user_id, data):
    with engine.begin() as conn:
        meeting = row(conn, actor, meeting_id, "attendance.manage", True, True)
        if meeting["status"] not in {"SCHEDULED", "COMPLETED"}:
            raise ServiceError(409, "Meeting is not open for attendance")
        if not conn.execute(
            text("SELECT 1 FROM meeting_recipients WHERE meeting_id=:id AND user_id=:user"),
            {"id": meeting_id, "user": user_id},
        ).scalar_one_or_none():
            raise ServiceError(404, "Attendee not found")
        old = (
            conn.execute(
                text(
                    "SELECT * FROM meeting_attendance WHERE meeting_id=:id AND user_id=:user "
                    "FOR UPDATE"
                ),
                {"id": meeting_id, "user": user_id},
            )
            .mappings()
            .first()
        )
        if (old["version"] if old else 0) != data.version:
            raise ServiceError(409, "Attendance version conflict")
        if old and len((data.reason or "").strip()) < 8:
            raise ServiceError(422, "Meaningful correction reason required")
        if meeting["starts_at"] > datetime.now(UTC) and data.attendance_status != "EXCUSED":
            raise ServiceError(409, "Meeting has not started")
        saved = write_attendance(
            conn,
            actor,
            meeting,
            user_id,
            data.attendance_status,
            old,
            data.reason.strip() if data.reason else None,
        )
        return Attendance(**saved)


def attendance(engine, actor, meeting_id, limit, offset, own=False):
    with engine.connect() as conn:
        if own:
            row(conn, actor, meeting_id)
            op.require(actor, "attendance.view_own")
        else:
            row(conn, actor, meeting_id, "attendance.manage", True)
        rows = conn.execute(
            text(
                "SELECT * FROM meeting_attendance WHERE meeting_id=:id "
                "AND (:all OR user_id=:user) ORDER BY user_id LIMIT :limit OFFSET :offset"
            ),
            {
                "id": meeting_id,
                "all": not own,
                "user": actor.user_id,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return AttendancePage(items=[Attendance(**r) for r in rows], limit=limit, offset=offset)


def request_absence(engine, actor, meeting_id, data):
    op.require(actor, "absence.request")
    with engine.begin() as conn:
        meeting = row(conn, actor, meeting_id, lock=True)
        if meeting["status"] != "SCHEDULED" or meeting["starts_at"] <= datetime.now(UTC):
            raise ServiceError(409, "Upcoming scheduled meeting required")
        if not conn.execute(
            text("SELECT 1 FROM meeting_recipients WHERE meeting_id=:id AND user_id=:user"),
            {"id": meeting_id, "user": actor.user_id},
        ).scalar_one_or_none():
            raise ServiceError(404, "Meeting not found")
        if conn.execute(
            text("SELECT 1 FROM meeting_absence_requests WHERE meeting_id=:id AND user_id=:user"),
            {"id": meeting_id, "user": actor.user_id},
        ).scalar_one_or_none():
            raise ServiceError(409, "Absence request already exists")
        saved = (
            conn.execute(
                text("""INSERT INTO meeting_absence_requests(meeting_id,user_id,reason)
          VALUES (:meeting,:user,:reason) RETURNING *"""),
                {"meeting": meeting_id, "user": actor.user_id, "reason": data.reason},
            )
            .mappings()
            .one()
        )
        absence_log(conn, actor, meeting, saved, None)
        return Absence(**saved)


def absence_log(conn, actor, meeting, saved, old):
    conn.execute(
        text("""INSERT INTO absence_history(request_id,actor_user_id,old_status,new_status,
      version) VALUES (:id,:actor,:old,:new,:version)"""),
        {
            "id": saved["id"],
            "actor": actor.user_id,
            "old": old,
            "new": saved["status"],
            "version": saved["version"],
        },
    )
    append_audit(
        conn,
        actor.user_id,
        "meetings.absence",
        "absence_request",
        saved["id"],
        {"meeting_id": str(meeting["id"]), "status": saved["status"], "version": saved["version"]},
    )


def decide_absence(engine, actor, meeting_id, request_id, data):
    deciding = data.status != "WITHDRAWN"
    op.require(actor, "attendance.manage" if deciding else "absence.request")
    with engine.begin() as conn:
        meeting = row(
            conn,
            actor,
            meeting_id,
            "attendance.manage" if deciding else "meetings.view",
            deciding,
            True,
        )
        old = (
            conn.execute(
                text(
                    "SELECT * FROM meeting_absence_requests WHERE id=:id AND meeting_id=:meeting "
                    "FOR UPDATE"
                ),
                {"id": request_id, "meeting": meeting_id},
            )
            .mappings()
            .first()
        )
        if old is None or not deciding and old["user_id"] != actor.user_id:
            raise ServiceError(404, "Absence request not found")
        op.version(old, data.version)
        if old["status"] != "REQUESTED" or meeting["status"] != "SCHEDULED":
            raise ServiceError(409, "Absence decision is closed")
        if deciding and len((data.reason or "").strip()) < 8:
            raise ServiceError(422, "Meaningful decision reason required")
        if data.status == "APPROVED":
            attendance = (
                conn.execute(
                    text(
                        "SELECT * FROM meeting_attendance WHERE meeting_id=:meeting "
                        "AND user_id=:user FOR UPDATE"
                    ),
                    {"meeting": meeting_id, "user": old["user_id"]},
                )
                .mappings()
                .first()
            )
            if attendance:
                raise ServiceError(409, "Existing attendance requires audited correction")
            write_attendance(conn, actor, meeting, old["user_id"], "EXCUSED")
        saved = (
            conn.execute(
                text("""UPDATE meeting_absence_requests SET status=:status,
          decided_by_user_id=:actor,decided_at=CASE WHEN :deciding THEN NOW() ELSE NULL END,
          decision_reason=:reason WHERE id=:id RETURNING *"""),
                {
                    "id": request_id,
                    "status": data.status,
                    "actor": actor.user_id if deciding else None,
                    "deciding": deciding,
                    "reason": data.reason.strip() if deciding else None,
                },
            )
            .mappings()
            .one()
        )
        absence_log(conn, actor, meeting, saved, old["status"])
        if deciding:
            emit(
                conn,
                saved["user_id"],
                "ABSENCE_DECIDED",
                meeting_id,
                f"absence:{saved['id']}:{saved['version']}",
            )
        return Absence(**saved)


def absences(engine, actor, meeting_id, limit, offset):
    with engine.connect() as conn:
        can_manage = actor.can("attendance.manage")
        meeting = row(
            conn,
            actor,
            meeting_id,
            "attendance.manage" if can_manage else "meetings.view",
            can_manage,
        )
        rows = conn.execute(
            text(
                "SELECT * FROM meeting_absence_requests WHERE meeting_id=:id "
                "AND (:manager OR user_id=:user) ORDER BY created_at DESC,id "
                "LIMIT :limit OFFSET :offset"
            ),
            {
                "id": meeting_id,
                "manager": manager(actor, meeting, "attendance.manage"),
                "user": actor.user_id,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return AbsencePage(items=[Absence(**r) for r in rows], limit=limit, offset=offset)


def history(engine, actor, meeting_id, limit, offset):
    with engine.connect() as conn:
        row(conn, actor, meeting_id, "meetings.manage", True)
        rows = conn.execute(
            text(
                "SELECT * FROM meeting_activity WHERE meeting_id=:id ORDER BY id DESC "
                "LIMIT :limit OFFSET :offset"
            ),
            {"id": meeting_id, "limit": limit, "offset": offset},
        ).mappings()
        return ActivityPage(items=[Activity(**r) for r in rows], limit=limit, offset=offset)


def protected_history(engine, actor, meeting_id, target, limit, offset, *, absence=False):
    with engine.connect() as conn:
        can_manage = actor.can("attendance.manage")
        if not can_manage and not absence:
            op.require(actor, "attendance.view_own")
        row(
            conn,
            actor,
            meeting_id,
            "attendance.manage" if can_manage else "meetings.view",
            can_manage,
        )
        if absence:
            record = (
                conn.execute(
                    text(
                        "SELECT id,user_id FROM meeting_absence_requests "
                        "WHERE meeting_id=:meeting AND id=:id"
                    ),
                    {"meeting": meeting_id, "id": target},
                )
                .mappings()
                .first()
            )
        else:
            record = (
                conn.execute(
                    text(
                        "SELECT id,user_id FROM meeting_attendance WHERE meeting_id=:meeting "
                        "AND user_id=:user"
                    ),
                    {"meeting": meeting_id, "user": target},
                )
                .mappings()
                .first()
            )
        if record is None or not can_manage and record["user_id"] != actor.user_id:
            raise ServiceError(404, "History not found")
        table, column = (
            ("absence_history", "request_id")
            if absence
            else ("attendance_history", "attendance_id")
        )
        rows = conn.execute(
            text(
                f"SELECT * FROM {table} WHERE {column}=:id ORDER BY id DESC "
                "LIMIT :limit OFFSET :offset"
            ),
            {"id": record["id"], "limit": limit, "offset": offset},
        ).mappings()
        if absence:
            return AbsenceHistoryPage(
                items=[AbsenceHistory(**r) for r in rows], limit=limit, offset=offset
            )
        return AttendanceHistoryPage(
            items=[AttendanceHistory(**r) for r in rows], limit=limit, offset=offset
        )


def report(engine, actor, meeting_id):
    with engine.connect() as conn:
        row(conn, actor, meeting_id, "reports.view", True)
        totals = (
            conn.execute(
                text(
                    "SELECT COUNT(*) AS total,COUNT(*) FILTER(WHERE is_mandatory_snapshot) "
                    "AS mandatory FROM meeting_recipients WHERE meeting_id=:id"
                ),
                {"id": meeting_id},
            )
            .mappings()
            .one()
        )
        attendance = dict(
            conn.execute(
                text(
                    "SELECT attendance_status,COUNT(*) FROM meeting_attendance "
                    "WHERE meeting_id=:id GROUP BY attendance_status"
                ),
                {"id": meeting_id},
            )
            .tuples()
            .all()
        )
        absence = dict(
            conn.execute(
                text(
                    "SELECT status,COUNT(*) FROM meeting_absence_requests "
                    "WHERE meeting_id=:id GROUP BY status"
                ),
                {"id": meeting_id},
            )
            .tuples()
            .all()
        )
        return MeetingReport(
            recipients=totals["total"],
            mandatory=totals["mandatory"],
            attendance=attendance,
            absence_requests=absence,
        )
