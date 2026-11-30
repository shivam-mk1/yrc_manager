from sqlalchemy import text

from yrc.core import operations as op
from yrc.core.config import get_settings
from yrc.core.csv_export import render_csv
from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.reports.contracts import Contribution, ContributionPage, Overview

# Fixed SQL fragments only;no caller-supplied identifiers/SQL.
SOURCES = {
    "requests": ("blood_requests", "domain_id", "created_at", "status"),
    "donors": ("donor_profiles", "domain_id", "created_at", "blood_group"),
    "donations": (
        "donations",
        "domain_id",
        "donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'",
        "donation_type",
    ),
    "donation_blood_groups": (
        "donations",
        "domain_id",
        "donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'",
        "blood_group_snapshot",
    ),
    "goodies": (
        "donations",
        "domain_id",
        "donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'",
        "goodies_status",
    ),
    "events": ("events", "domain_id", "starts_at", "status"),
    "tasks": ("tasks", "domain_id", "created_at", "status"),
    "meetings": ("meetings", "domain_id", "starts_at", "status"),
    "notices": ("notices", "domain_id", "published_at", "state"),
}
JOINS = {
    "coordination": (
        "request_volunteers a JOIN blood_requests p ON p.id=a.request_id",
        "p.domain_id",
        "a.created_at",
        "a.participation_status",
    ),
    "matches": (
        "request_donor_matches a JOIN blood_requests p ON p.id=a.request_id",
        "p.domain_id",
        "a.created_at",
        "a.match_status",
    ),
    "registrations": (
        "event_registrations a JOIN events p ON p.id=a.event_id",
        "p.domain_id",
        "a.registered_at",
        "a.status",
    ),
    "allocations": (
        "event_allocations a JOIN events p ON p.id=a.event_id",
        "p.domain_id",
        "a.created_at",
        "a.status",
    ),
    "attendance": (
        "meeting_attendance a JOIN meetings p ON p.id=a.meeting_id",
        "p.domain_id",
        "a.marked_at",
        "a.attendance_status",
    ),
    "absence_requests": (
        "meeting_absence_requests a JOIN meetings p ON p.id=a.meeting_id",
        "p.domain_id",
        "a.created_at",
        "a.status",
    ),
    "acknowledgements": (
        "notice_acknowledgements a JOIN notices p ON p.id=a.notice_id",
        "p.domain_id",
        "a.acknowledged_at",
        "'ACKNOWLEDGED'",
    ),
}


def scope(conn, actor, domain, starts, ends):
    op.require(actor, "reports.view")
    if (
        ends <= starts
        or (ends - starts).total_seconds() > get_settings().report_max_range_days * 86400
    ):
        raise ServiceError(422, "Invalid or excessive report date range")
    if domain is None:
        if not actor.manages_domain(None):
            raise ServiceError(403, "A managed domain is required")
    else:
        op.domain(conn, actor, domain, "reports.view")
    return {"domain": domain, "all": domain is None, "starts": starts, "ends": ends}


def condition(domain, at):
    return f"(:all OR {domain}=:domain) AND {at}>=:starts AND {at}<:ends"


def overview(engine, actor, domain, starts, ends):
    with engine.connect() as conn:
        params = scope(conn, actor, domain, starts, ends)
        metrics = {}
        for name, (table, field, at, group) in {**SOURCES, **JOINS}.items():
            query = (
                f"SELECT {group},COUNT(*) FROM {table} WHERE "
                + condition(field, at)
                + " GROUP BY 1"
            )
            metrics[name] = {str(k): v for k, v in conn.execute(text(query), params).tuples().all()}
        metrics["current_memberships"] = dict(
            conn.execute(
                text("""SELECT
          CASE WHEN u.is_active AND ud.is_active THEN 'ACTIVE' ELSE 'INACTIVE' END,COUNT(*)
          FROM user_domains ud JOIN users u ON u.id=ud.user_id JOIN roles r ON r.id=u.role_id
          WHERE (:all OR ud.domain_id=:domain) AND r.name='Volunteer'
          GROUP BY u.is_active AND ud.is_active"""),
                params,
            )
            .tuples()
            .all()
        )
        units = conn.execute(
            text(
                "SELECT COALESCE(SUM(units_donated),0) FROM donations WHERE "
                + condition("domain_id", "donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'")
            ),
            params,
        ).scalar_one()
        return Overview(
            domain_id=domain, starts_at=starts, ends_at=ends, metrics=metrics, donated_units=units
        )


def contribution_sql():
    return """
      SELECT user_id,SUM(self_donations)::bigint AS self_donations,
       SUM(arranged_donations)::bigint AS arranged_donations,
       SUM(recorded_donations)::bigint AS recorded_donations,
       SUM(request_participations)::bigint AS request_participations,
       SUM(event_allocations)::bigint AS event_allocations,
       SUM(task_assignments)::bigint AS task_assignments,
       SUM(attendance_marks)::bigint AS attendance_marks
      FROM (
       SELECT self_donor_user_id AS user_id,COUNT(*) AS self_donations,0 AS arranged_donations,
         0 AS recorded_donations,0 AS request_participations,0 AS event_allocations,
         0 AS task_assignments,0 AS attendance_marks FROM donations WHERE donation_type='SELF'
         AND (:all OR domain_id=:domain)
         AND donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'>=:starts
         AND donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'<:ends GROUP BY self_donor_user_id
       UNION ALL SELECT arranged_by_user_id,0,COUNT(*),0,0,0,0,0 FROM donations
         WHERE arranged_by_user_id IS NOT NULL AND (:all OR domain_id=:domain)
         AND donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'>=:starts
         AND donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'<:ends GROUP BY arranged_by_user_id
       UNION ALL SELECT recorded_by_user_id,0,0,COUNT(*),0,0,0,0 FROM donations
         WHERE (:all OR domain_id=:domain)
         AND donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'>=:starts
         AND donation_date::timestamp AT TIME ZONE 'Asia/Kolkata'<:ends GROUP BY recorded_by_user_id
       UNION ALL SELECT a.volunteer_user_id,0,0,0,COUNT(*),0,0,0 FROM request_volunteers a
         JOIN blood_requests p ON p.id=a.request_id WHERE (:all OR p.domain_id=:domain)
         AND EXISTS(SELECT 1 FROM request_activity ra WHERE ra.participant_id=a.id
          AND ra.event_type IN ('JOINED','WORK_STARTED','DONOR_FOUND')
          AND ra.created_at>=:starts AND ra.created_at<:ends) GROUP BY a.volunteer_user_id
       UNION ALL SELECT a.user_id,0,0,0,0,COUNT(*),0,0 FROM event_allocations a
         JOIN events p ON p.id=a.event_id WHERE (:all OR p.domain_id=:domain)
         AND a.created_at>=:starts AND a.created_at<:ends GROUP BY a.user_id
       UNION ALL SELECT a.user_id,0,0,0,0,0,COUNT(*),0 FROM task_assignees a
         JOIN tasks p ON p.id=a.task_id WHERE (:all OR p.domain_id=:domain)
         AND a.assigned_at>=:starts AND a.assigned_at<:ends GROUP BY a.user_id
       UNION ALL SELECT a.user_id,0,0,0,0,0,0,COUNT(*) FROM meeting_attendance a
         JOIN meetings p ON p.id=a.meeting_id WHERE (:all OR p.domain_id=:domain)
         AND a.marked_at>=:starts AND a.marked_at<:ends GROUP BY a.user_id
      ) activity WHERE user_id IS NOT NULL GROUP BY user_id ORDER BY user_id
    """


def contributions(engine, actor, domain, starts, ends, limit, offset):
    with engine.connect() as conn:
        params = scope(conn, actor, domain, starts, ends)
        rows = conn.execute(
            text(contribution_sql() + " LIMIT :limit OFFSET :offset"),
            {**params, "limit": limit, "offset": offset},
        ).mappings()
        return ContributionPage(items=[Contribution(**r) for r in rows], limit=limit, offset=offset)


def export(engine, actor, domain, starts, ends):
    with engine.begin() as conn:
        params = scope(conn, actor, domain, starts, ends)
        pieces = []
        for name, (table, field, at, state) in SOURCES.items():
            if name in {"donors", "goodies", "donation_blood_groups"}:
                continue
            pieces.append(
                f"SELECT '{name}' AS source,id,{at} AS occurred_at,{state} AS state "
                f"FROM {table} WHERE " + condition(field, at)
            )
        maximum = get_settings().report_export_limit
        rows = conn.execute(
            text(
                "SELECT * FROM ("
                + " UNION ALL ".join(pieces)
                + ") r ORDER BY occurred_at,source,id LIMIT :limit"
            ),
            {**params, "limit": maximum + 1},
        ).all()
        if len(rows) > maximum:
            raise ServiceError(413, "Report exceeds export row limit;narrow date/domain filters")
        append_audit(
            conn,
            actor.user_id,
            "reports.export",
            "report",
            None,
            {"domain_id": str(domain) if domain else None, "rows": len(rows)},
        )
        return render_csv(["source", "id", "occurred_at", "state"], rows)
