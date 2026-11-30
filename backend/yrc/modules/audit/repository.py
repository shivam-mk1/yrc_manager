import json
from uuid import UUID

from sqlalchemy import Connection, text


def append_audit(
    conn: Connection,
    actor_id: UUID | None,
    action: str,
    entity_type: str,
    entity_id: UUID | None,
    metadata: dict | None = None,
) -> None:
    """Only pass non-sensitive IDs, states or field names; never request payloads."""
    scoped = conn.execute(
        text("""SELECT EXISTS(SELECT 1 FROM pg_attribute
        WHERE attrelid='audit_logs'::regclass AND attname='domain_id' AND NOT attisdropped)
    """)
    ).scalar_one()
    domain_id = audit_domain(conn, entity_type, entity_id, metadata) if scoped else None
    column = ",domain_id" if scoped else ""
    value = ",:domain" if scoped else ""
    conn.execute(
        text(f"""
        INSERT INTO audit_logs(actor_user_id, action, entity_type, entity_id, after_data{column})
        VALUES (:actor, :action, :entity, :id, CAST(:metadata AS jsonb){value})
    """),
        {
            "actor": actor_id,
            "action": action,
            "entity": entity_type,
            "id": entity_id,
            "metadata": json.dumps(metadata or {}),
            "domain": domain_id,
        },
    )


def audit_domain(conn, entity_type, entity_id, metadata):
    direct = {
        "request": "blood_requests",
        "blood_request": "blood_requests",
        "donor": "donor_profiles",
        "donor_profile": "donor_profiles",
        "donation": "donations",
        "event": "events",
        "task": "tasks",
        "meeting": "meetings",
        "notice": "notices",
    }
    joined = {
        "request_participant": ("request_volunteers", "request_id", "blood_requests"),
        "registration": ("event_registrations", "event_id", "events"),
        "allocation": ("event_allocations", "event_id", "events"),
        "attendance": ("meeting_attendance", "meeting_id", "meetings"),
        "absence_request": ("meeting_absence_requests", "meeting_id", "meetings"),
    }
    if entity_id and entity_type in direct:
        return conn.execute(
            text(f"SELECT domain_id FROM {direct[entity_type]} WHERE id=:id"), {"id": entity_id}
        ).scalar_one_or_none()
    if entity_id and entity_type in joined:
        child, column, parent = joined[entity_type]
        return conn.execute(
            text(
                f"SELECT p.domain_id FROM {child} c JOIN {parent} p "
                f"ON p.id=c.{column} WHERE c.id=:id"
            ),
            {"id": entity_id},
        ).scalar_one_or_none()
    try:
        domain = UUID(str((metadata or {}).get("domain_id")))
    except (ValueError, TypeError):
        return None
    return conn.execute(
        text("SELECT id FROM domains WHERE id=:id"), {"id": domain}
    ).scalar_one_or_none()
