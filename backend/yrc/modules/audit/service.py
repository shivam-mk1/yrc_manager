import re
from uuid import UUID

from sqlalchemy import text

from yrc.core.errors import ServiceError
from yrc.modules.audit.contracts import AuditEvent, AuditPage

IDS = {
    "domain_id",
    "request_id",
    "event_id",
    "meeting_id",
    "notice_id",
    "donor_profile_id",
    "donation_id",
    "target_user_id",
    "backup_id",
    "restore_id",
}
NUMBERS = {"version", "tag_version", "rows", "count", "role_id", "attempt", "pending", "provided"}
FIELDS = {
    "title",
    "body",
    "description",
    "venue",
    "starts_at",
    "ends_at",
    "status",
    "state",
    "role",
    "is_active",
    "is_pinned",
    "domain_id",
    "audience",
    "requires_ack",
    "is_mandatory",
    "meeting_mode",
    "meeting_url",
    "attachment_file_id",
    "blood_group",
    "interval_category",
    "full_name",
    "email",
    "phone",
    "is_student",
    "roll_number",
    "priority",
    "due_at",
    "expires_at",
}
STATES = {
    "PENDING",
    "PROVIDED",
    "OPEN",
    "IN_PROGRESS",
    "PARTIALLY_FULFILLED",
    "FULFILLED",
    "CANCELLED",
    "EXPIRED",
    "TAGGED",
    "SELF_JOINED",
    "NOTIFIED",
    "ACKNOWLEDGED",
    "WORKING",
    "DONOR_FOUND",
    "WITHDRAWN",
    "UNAVAILABLE",
    "DONE",
    "IDENTIFIED",
    "CONTACTED",
    "CONFIRMED",
    "DONATED",
    "DECLINED",
    "ASSIGNED",
    "ACCEPTED",
    "COMPLETED",
    "DRAFT",
    "SCHEDULED",
    "PUBLISHED",
    "ARCHIVED",
    "LEGACY",
    "REGISTERED",
    "WAITLISTED",
    "SELECTED",
    "REJECTED",
    "ATTENDED",
    "APPROVED",
    "REQUESTED",
    "PRESENT",
    "ABSENT",
    "EXCUSED",
    "LATE",
    "QUEUED",
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    "BLOCKED",
    "STAGED",
    "PRE_BACKUP",
    "RETIRING",
    "RETIRED",
}
ENTITIES = {
    "requisition_document",
    "file",
    "user",
    "role",
    "invitation",
    "session",
    "file_asset",
    "ocr_extraction",
    "request",
    "blood_request",
    "request_participant",
    "donor",
    "donor_profile",
    "donation",
    "match",
    "goodies",
    "device",
    "notification",
    "event",
    "registration",
    "allocation",
    "task",
    "task_assignment",
    "meeting",
    "attendance",
    "absence_request",
    "notice",
    "volunteer",
    "availability",
    "membership",
    "backup",
    "restore",
    "report",
}
ACTION_PARTS = {
    "public_upload",
    "image_update",
    "auth",
    "invitation",
    "accept",
    "invite",
    "login",
    "logout",
    "users",
    "update",
    "permissions",
    "replace",
    "files",
    "upload",
    "read",
    "requests",
    "request",
    "create",
    "tagged",
    "tag_removed",
    "joined",
    "acknowledged",
    "declined",
    "work_started",
    "donor_found",
    "withdrawn",
    "donor",
    "donation",
    "photo",
    "attach",
    "self_profile",
    "match",
    "transition",
    "goodies",
    "provided",
    "override",
    "device",
    "register",
    "deactivate",
    "notifications",
    "retry",
    "volunteers",
    "membership",
    "availability",
    "created",
    "updated",
    "activated",
    "deactivated",
    "cancelled",
    "events",
    "tasks",
    "registrations",
    "allocations",
    "assigned",
    "reassigned",
    "accepted",
    "completed",
    "meetings",
    "published",
    "scheduled",
    "attendance",
    "absence",
    "requested",
    "approved",
    "rejected",
    "notices",
    "publish",
    "schedule",
    "cancel_schedule",
    "pin",
    "unpin",
    "withdraw",
    "archive",
    "acknowledge",
    "ack_export",
    "attachment",
    "reports",
    "export",
    "backups",
    "restores",
    "claimed",
    "recovered",
    "succeeded",
    "failed",
    "blocked",
    "staged",
    "pre_backup",
    "retiring",
    "retired",
    "dead",
    "disabled",
    "enabled",
}
ROLES = {"Volunteer", "Domain Lead", "Coordinator", "YRC Admin", "Super Admin"}


def safe_metadata(metadata, permissions):
    if not isinstance(metadata, dict):
        return {}
    safe = {}
    for key, value in metadata.items():
        if key in IDS:
            try:
                safe[key] = str(UUID(str(value))) if value is not None else None
            except (ValueError, TypeError):
                pass
        elif key in NUMBERS and type(value) is int and value >= 0:
            safe[key] = value
        elif key in {"is_active", "is_pinned", "enabled"} and type(value) is bool:
            safe[key] = value
        elif (
            key in {"status", "old_status", "new_status"}
            and isinstance(value, str)
            and value in STATES
        ):
            safe[key] = value
        elif key == "role" and isinstance(value, str) and value in ROLES:
            safe[key] = value
        elif key == "fields" and isinstance(value, list):
            safe[key] = [v for v in value if isinstance(v, str) and v in FIELDS]
        elif key == "permissions" and isinstance(value, list):
            safe[key] = [v for v in value if isinstance(v, str) and v in permissions]
    return safe


def listing(
    engine,
    actor,
    limit,
    cursor,
    actor_id=None,
    action=None,
    entity_type=None,
    entity_id=None,
    starts=None,
    ends=None,
):
    if not actor.can("audit.view"):
        raise ServiceError(403, "Permission denied")
    if starts and ends and ends <= starts:
        raise ServiceError(422, "Invalid audit date interval")
    with engine.connect() as conn:
        domains = [d for d in actor.domain_ids if actor.manages_domain(d)]
        rows = (
            conn.execute(
                text("""SELECT id,actor_user_id,action,entity_type,entity_id,domain_id,
          after_data,created_at FROM audit_logs
          WHERE (:global OR domain_id=ANY(CAST(:domains AS uuid[])))
          AND (CAST(:cursor AS bigint) IS NULL OR id<:cursor)
          AND (CAST(:actor AS uuid) IS NULL OR actor_user_id=:actor)
          AND (CAST(:action AS text) IS NULL OR action=:action)
          AND (CAST(:entity AS text) IS NULL OR entity_type=:entity)
          AND (CAST(:id AS uuid) IS NULL OR entity_id=:id)
          AND (CAST(:starts AS timestamptz) IS NULL OR created_at>=:starts)
          AND (CAST(:ends AS timestamptz) IS NULL OR created_at<:ends)
          ORDER BY id DESC LIMIT :limit"""),
                {
                    "global": actor.manages_domain(None),
                    "domains": domains,
                    "cursor": cursor,
                    "actor": actor_id,
                    "action": action,
                    "entity": entity_type,
                    "id": entity_id,
                    "starts": starts,
                    "ends": ends,
                    "limit": limit,
                },
            )
            .mappings()
            .all()
        )
        permissions = set(conn.execute(text("SELECT permission_key FROM permissions")).scalars())
        items = []
        for r in rows:
            items.append(
                AuditEvent(
                    id=r["id"],
                    actor_user_id=r["actor_user_id"],
                    entity_id=r["entity_id"],
                    domain_id=r["domain_id"],
                    created_at=r["created_at"],
                    action=r["action"]
                    if re.fullmatch(r"[a-z_]+(?:\.[a-z_]+)+", r["action"])
                    and all(part in ACTION_PARTS for part in r["action"].split("."))
                    else "legacy.action",
                    entity_type=r["entity_type"] if r["entity_type"] in ENTITIES else "legacy",
                    after_data=safe_metadata(r["after_data"], permissions),
                )
            )
        return AuditPage(items=items, next_before_id=rows[-1]["id"] if len(rows) == limit else None)
