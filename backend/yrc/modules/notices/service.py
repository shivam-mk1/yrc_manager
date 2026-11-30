from datetime import UTC, datetime

from sqlalchemy import text

from yrc.core import operations as op
from yrc.core.config import get_settings
from yrc.core.csv_export import render_csv
from yrc.core.errors import ServiceError
from yrc.modules.audit.repository import append_audit
from yrc.modules.notices import repository as repo
from yrc.modules.notices.contracts import (
    Acknowledgement,
    History,
    HistoryPage,
    Notice,
    NoticePage,
    Recipient,
    RecipientPage,
)
from yrc.modules.notifications.emitter import emit_snapshot


def manages(actor, notice):
    return actor.can("notices.manage") and actor.manages_domain(notice["domain_id"])


def scope(conn, actor, domain_id, permission="notices.manage"):
    op.require(actor, permission)
    if domain_id is None:
        if not actor.manages_domain(None):
            raise ServiceError(404, "Notice scope not found")
    else:
        op.domain(conn, actor, domain_id, permission)


def active(notice):
    return notice["state"] == "PUBLISHED" and (
        notice["expires_at"] is None or notice["expires_at"] > datetime.now(UTC)
    )


def row(conn, actor, notice_id, *, manage=False, lock=False):
    op.require(actor, "notices.manage" if manage else "notices.view")
    saved = (
        conn.execute(
            text("SELECT * FROM notices WHERE id=:id" + (" FOR UPDATE" if lock else "")),
            {"id": notice_id},
        )
        .mappings()
        .first()
    )
    if saved is None:
        raise ServiceError(404, "Notice not found")
    if manage:
        scope(conn, actor, saved["domain_id"])
    elif not manages(actor, saved):
        if (
            not active(saved)
            or not conn.execute(
                text("SELECT 1 FROM notice_recipients WHERE notice_id=:id AND user_id=:user"),
                {"id": notice_id, "user": actor.user_id},
            ).scalar_one_or_none()
        ):
            raise ServiceError(404, "Notice not found")
    return saved


def log(conn, actor, notice, event, old=None, fields=None):
    actor_id = actor.user_id if actor else None
    conn.execute(
        text("""INSERT INTO notice_history(notice_id,actor_user_id,event_type,old_state,
      new_state,version,changed_fields,previous_attachment_id,attachment_id,
      previous_publish_at,publish_at) VALUES (:id,:actor,:event,:old,:new,:version,:fields,
      :old_asset,:asset,:old_publish,:publish)"""),
        {
            "id": notice["id"],
            "actor": actor_id,
            "event": event,
            "old": old["state"] if old else None,
            "new": notice["state"],
            "version": notice["version"],
            "fields": fields or [],
            "old_asset": old["attachment_file_id"] if old else None,
            "asset": notice["attachment_file_id"],
            "old_publish": old["publish_at"] if old else None,
            "publish": notice["publish_at"],
        },
    )
    append_audit(
        conn,
        actor_id,
        "notices." + event.lower(),
        "notice",
        notice["id"],
        {"version": notice["version"], "fields": fields or []},
    )


def configure(conn, actor, notice, audience):
    if audience.all_active and notice["domain_id"] is not None:
        raise ServiceError(422, "All-active targeting requires organization-wide scope")
    domains = audience.domain_ids or (
        [notice["domain_id"]] if notice["domain_id"] and audience.include_filter_members else []
    )
    for domain in domains:
        scope(conn, actor, domain)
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
                text("""SELECT u.id FROM users u WHERE u.is_active
          AND u.id=ANY(CAST(:ids AS uuid[])) AND (:global OR EXISTS(SELECT 1 FROM user_domains ud
           JOIN domains d ON d.id=ud.domain_id AND d.is_active
           WHERE ud.user_id=u.id AND ud.is_active
            AND ud.domain_id=ANY(CAST(:domains AS uuid[]))))"""),
                {
                    "ids": audience.user_ids,
                    "global": actor.manages_domain(None),
                    "domains": list(actor.domain_ids),
                },
            ).scalars()
        )
        if known != set(audience.user_ids):
            raise ServiceError(404, "Audience member not found")
    for table, column, values in [
        ("notice_audience_domains", "domain_id", domains),
        ("notice_audience_roles", "role_id", audience.role_ids),
        ("notice_audience_users", "user_id", audience.user_ids),
    ]:
        conn.execute(text(f"DELETE FROM {table} WHERE notice_id=:id"), {"id": notice["id"]})
        if values:
            conn.execute(
                text(f"INSERT INTO {table}(notice_id,{column}) VALUES (:id,:value)"),
                [{"id": notice["id"], "value": v} for v in values],
            )


def create(engine, actor, data):
    with engine.begin() as conn:
        scope(conn, actor, data.domain_id)
        if data.audience.all_active and data.domain_id is not None:
            raise ServiceError(422, "All-active targeting requires organization-wide scope")
        saved = (
            conn.execute(
                text("""INSERT INTO notices(domain_id,title,body,expires_at,requires_ack,
          is_pinned,created_by_user_id,include_all_active,include_filter_members)
          VALUES (:domain_id,:title,:body,:expires_at,:requires_ack,:is_pinned,:actor,:all,:filter)
          RETURNING *"""),
                {
                    **data.model_dump(exclude={"audience"}),
                    "actor": actor.user_id,
                    "all": data.audience.all_active,
                    "filter": data.audience.include_filter_members,
                },
            )
            .mappings()
            .one()
        )
        configure(conn, actor, saved, data.audience)
        log(conn, actor, saved, "CREATED")
        return Notice(**saved)


def listing(engine, actor, limit, offset, domain_id=None, state=None, manage=False):
    op.require(actor, "notices.manage" if manage else "notices.view")
    with engine.connect() as conn:
        global_scope = actor.manages_domain(None)
        if manage and domain_id is not None:
            scope(conn, actor, domain_id)
        rows = conn.execute(
            text("""SELECT n.* FROM notices n WHERE
          (CAST(:domain AS uuid) IS NULL OR n.domain_id=:domain)
          AND (CAST(:state AS text) IS NULL OR n.state=:state)
          AND ((:manage AND (:global OR n.domain_id=ANY(CAST(:domains AS uuid[]))))
           OR (NOT :manage AND n.state='PUBLISHED' AND (n.expires_at IS NULL OR n.expires_at>NOW())
             AND EXISTS(SELECT 1 FROM notice_recipients r
               WHERE r.notice_id=n.id AND r.user_id=:user)))
          ORDER BY is_pinned DESC,COALESCE(published_at,created_at) DESC,id
          LIMIT :limit OFFSET :offset"""),
            {
                "domain": domain_id,
                "state": state,
                "manage": manage,
                "global": global_scope,
                "domains": list(actor.domain_ids) if actor.role == "Domain Lead" else [],
                "user": actor.user_id,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return NoticePage(items=[Notice(**r) for r in rows], limit=limit, offset=offset)


def detail(engine, actor, notice_id):
    with engine.connect() as conn:
        return Notice(**row(conn, actor, notice_id))


def update(engine, actor, notice_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, notice_id, manage=True, lock=True)
        op.version(old, data.version)
        if old["state"] != "DRAFT":
            raise ServiceError(409, "Only draft notices can be edited")
        audience = data.audience
        saved = (
            conn.execute(
                text("""UPDATE notices SET title=:title,body=:body,expires_at=:expires_at,
          requires_ack=:requires_ack,is_pinned=:is_pinned,include_all_active=:all,
          include_filter_members=:filter WHERE id=:id RETURNING *"""),
                {
                    **data.model_dump(exclude={"audience"}),
                    "id": notice_id,
                    "all": audience.all_active if audience else old["include_all_active"],
                    "filter": audience.include_filter_members
                    if audience
                    else old["include_filter_members"],
                },
            )
            .mappings()
            .one()
        )
        if audience:
            configure(conn, actor, saved, audience)
        log(conn, actor, saved, "UPDATED", old, sorted(data.model_fields_set - {"version"}))
        return Notice(**saved)


def publish_locked(conn, actor, notice):
    if notice["state"] not in {"DRAFT", "SCHEDULED"}:
        raise ServiceError(409, "Notice cannot be republished")
    now = datetime.now(UTC)
    if notice["state"] == "SCHEDULED" and notice["publish_at"] > now:
        raise ServiceError(409, "Scheduled notice is not due")
    if notice["expires_at"] and notice["expires_at"] <= now:
        raise ServiceError(409, "Notice has expired")
    if repo.snapshot(conn, notice["id"]) == 0:
        raise ServiceError(422, "No eligible notice recipients")
    saved = (
        conn.execute(
            text("""UPDATE notices SET state='PUBLISHED',is_published=TRUE,
      published_at=NOW(),publish_attempt_count=publish_attempt_count+1,
      publish_blocked=FALSE,last_publish_error=NULL WHERE id=:id RETURNING *"""),
            {"id": notice["id"]},
        )
        .mappings()
        .one()
    )
    log(conn, actor, saved, "PUBLISHED", notice)
    emit_snapshot(conn, notice["id"], "NOTICE_PUBLISHED")
    return saved


def publish(engine, actor, notice_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, notice_id, manage=True, lock=True)
        op.version(old, data.version)
        return Notice(**publish_locked(conn, actor, old))


def schedule(engine, actor, notice_id, data):
    now = datetime.now(UTC)
    if data.publish_at <= now:
        raise ServiceError(422, "Publication time must be future")
    with engine.begin() as conn:
        old = row(conn, actor, notice_id, manage=True, lock=True)
        op.version(old, data.version)
        if old["state"] != "DRAFT":
            raise ServiceError(409, "Only drafts may be scheduled")
        if old["expires_at"] and old["expires_at"] <= data.publish_at:
            raise ServiceError(422, "Expiry must follow publication")
        saved = (
            conn.execute(
                text("""UPDATE notices SET state='SCHEDULED',publish_at=:at,
          scheduled_by_user_id=:actor,
          next_publish_attempt_at=:at,publish_attempt_count=0,publish_max_attempts=:max,
          publish_blocked=FALSE,last_publish_error=NULL WHERE id=:id RETURNING *"""),
                {
                    "id": notice_id,
                    "at": data.publish_at,
                    "max": get_settings().notice_publish_max_attempts,
                    "actor": actor.user_id,
                },
            )
            .mappings()
            .one()
        )
        log(conn, actor, saved, "SCHEDULED", old)
        return Notice(**saved)


def cancel_schedule(engine, actor, notice_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, notice_id, manage=True, lock=True)
        op.version(old, data.version)
        if old["state"] != "SCHEDULED":
            raise ServiceError(409, "Notice is not scheduled")
        saved = (
            conn.execute(
                text("""UPDATE notices SET state='DRAFT',publish_at=NULL,scheduled_by_user_id=NULL,
          publish_blocked=FALSE,last_publish_error=NULL,publish_attempt_count=0
          WHERE id=:id RETURNING *"""),
                {"id": notice_id},
            )
            .mappings()
            .one()
        )
        log(conn, actor, saved, "SCHEDULE_CANCELLED", old)
        return Notice(**saved)


def change_state(engine, actor, notice_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, notice_id, manage=True, lock=True)
        op.version(old, data.version)
        allowed = {
            "PUBLISHED": {"WITHDRAWN"},
            "DRAFT": {"ARCHIVED"},
            "EXPIRED": {"ARCHIVED"},
            "WITHDRAWN": {"ARCHIVED"},
            "LEGACY": {"ARCHIVED"},
        }
        if data.state not in allowed.get(old["state"], set()):
            raise ServiceError(422, "Invalid notice transition")
        if data.state == "WITHDRAWN" and len((data.reason or "").strip()) < 8:
            raise ServiceError(422, "Meaningful withdrawal reason required")
        saved = (
            conn.execute(
                text("""UPDATE notices SET state=:state,is_published=FALSE,
          withdrawal_reason=:reason WHERE id=:id RETURNING *"""),
                {
                    "id": notice_id,
                    "state": data.state,
                    "reason": data.reason.strip()
                    if data.state == "WITHDRAWN"
                    else old["withdrawal_reason"],
                },
            )
            .mappings()
            .one()
        )
        log(conn, actor, saved, "STATE_CHANGED", old)
        return Notice(**saved)


def pin(engine, actor, notice_id, data):
    with engine.begin() as conn:
        old = row(conn, actor, notice_id, manage=True, lock=True)
        op.version(old, data.version)
        if not active(old) or old["is_pinned"] == data.is_pinned:
            raise ServiceError(409, "Pin state is not applicable")
        saved = (
            conn.execute(
                text("UPDATE notices SET is_pinned=:pin WHERE id=:id RETURNING *"),
                {"id": notice_id, "pin": data.is_pinned},
            )
            .mappings()
            .one()
        )
        log(conn, actor, saved, "PIN_CHANGED", old, ["is_pinned"])
        return Notice(**saved)


def acknowledge(engine, actor, notice_id):
    op.require(actor, "notices.acknowledge")
    with engine.begin() as conn:
        notice = row(conn, actor, notice_id, lock=True)
        if not active(notice):
            raise ServiceError(404, "Notice not found")
        recipient = (
            conn.execute(
                text("SELECT * FROM notice_recipients WHERE notice_id=:id AND user_id=:user"),
                {"id": notice_id, "user": actor.user_id},
            )
            .mappings()
            .first()
        )
        if recipient is None:
            raise ServiceError(404, "Notice not found")
        if not recipient["requires_ack_snapshot"]:
            raise ServiceError(409, "Acknowledgement is not required")
        saved = (
            conn.execute(
                text("""INSERT INTO notice_acknowledgements(notice_id,user_id)
          VALUES (:notice,:user) ON CONFLICT DO NOTHING RETURNING *"""),
                {"notice": notice_id, "user": actor.user_id},
            )
            .mappings()
            .first()
        )
        if saved is None:
            saved = (
                conn.execute(
                    text(
                        "SELECT * FROM notice_acknowledgements "
                        "WHERE notice_id=:id AND user_id=:user"
                    ),
                    {"id": notice_id, "user": actor.user_id},
                )
                .mappings()
                .one()
            )
        else:
            log(conn, actor, notice, "ACKNOWLEDGED")
        return Acknowledgement(**saved)


def recipients(engine, actor, notice_id, limit, offset, outstanding=False):
    with engine.connect() as conn:
        row(conn, actor, notice_id, manage=True)
        op.require(actor, "reports.view")
        counts = (
            conn.execute(
                text("""SELECT COUNT(*) AS recipients,
          COUNT(*) FILTER(WHERE a.user_id IS NOT NULL) AS acknowledged,
          COUNT(*) FILTER(WHERE r.requires_ack_snapshot AND a.user_id IS NULL) AS outstanding
          FROM notice_recipients r LEFT JOIN notice_acknowledgements a ON a.notice_id=r.notice_id
           AND a.user_id=r.user_id WHERE r.notice_id=:id"""),
                {"id": notice_id},
            )
            .mappings()
            .one()
        )
        return RecipientPage(
            items=[
                Recipient(**r) for r in repo.recipients(conn, notice_id, limit, offset, outstanding)
            ],
            recipient_count=counts["recipients"],
            acknowledged_count=counts["acknowledged"],
            outstanding_count=counts["outstanding"],
            limit=limit,
            offset=offset,
        )


def export_acknowledgements(engine, actor, notice_id):
    with engine.begin() as conn:
        row(conn, actor, notice_id, manage=True)
        op.require(actor, "reports.view")
        rows = list(repo.recipients(conn, notice_id, 5001, 0))
        if len(rows) > 5000:
            raise ServiceError(413, "Export exceeds 5000-row limit;use paginated report")
        output = render_csv(
            ["user_id", "role_snapshot", "acknowledged_at"],
            [(r["user_id"], r["role_snapshot"], r["acknowledged_at"]) for r in rows],
        )
        append_audit(
            conn, actor.user_id, "notices.ack_export", "notice", notice_id, {"rows": len(rows)}
        )
        return output


def history(engine, actor, notice_id, limit, offset):
    with engine.connect() as conn:
        row(conn, actor, notice_id, manage=True)
        rows = conn.execute(
            text(
                "SELECT * FROM notice_history WHERE notice_id=:id ORDER BY id DESC "
                "LIMIT :limit OFFSET :offset"
            ),
            {"id": notice_id, "limit": limit, "offset": offset},
        ).mappings()
        return HistoryPage(items=[History(**r) for r in rows], limit=limit, offset=offset)


def targeting(engine, actor, notice_id):
    with engine.connect() as conn:
        return repo.targeting(conn, row(conn, actor, notice_id, manage=True))
