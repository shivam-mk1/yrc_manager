"""Internal static templates only. Caller owns authorization and transaction."""

from uuid import UUID

from sqlalchemy import Connection, text

TEMPLATES = {
    "TASK_ASSIGNED": "A task assignment is available.",
    "TASK_UPDATED": "A task assignment was updated.",
    "EVENT_ALLOCATED": "An event allocation is available.",
    "MEETING_CREATED": "A meeting invitation is available.",
    "MEETING_UPDATED": "A meeting update is available.",
    "ABSENCE_DECIDED": "An absence request decision is available.",
    "NOTICE_PUBLISHED": "A notice is available.",
}


def emit(conn: Connection, recipient: UUID, event: str, reference: UUID, key: str) -> UUID:
    if event not in TEMPLATES or not key or len(key) > 160:
        raise ValueError("Unsupported notification event/key")
    row = conn.execute(
        text("""
        INSERT INTO notifications(recipient_user_id,notification_type,title,body,reference_type,
            reference_id,push_status,dedupe_key)
        VALUES (:user,:event,'YRC update',:body,'OPERATION',:reference,'NOT_REQUIRED',:key)
        ON CONFLICT(dedupe_key) DO NOTHING RETURNING id
    """),
        {
            "user": recipient,
            "event": event,
            "body": TEMPLATES[event],
            "reference": reference,
            "key": key,
        },
    ).scalar_one_or_none()
    if row is not None:
        return row
    return conn.execute(
        text("""
        SELECT id FROM notifications WHERE dedupe_key=:key AND recipient_user_id=:user
          AND notification_type=:event AND reference_id=:reference
    """),
        {"key": key, "user": recipient, "event": event, "reference": reference},
    ).scalar_one()


def emit_snapshot(conn: Connection, reference: UUID, event: str, version: int = 1):
    """Set-based fanout from a fixed internal snapshot, never caller-supplied SQL."""
    sources = {
        "MEETING_CREATED": ("meeting_recipients", "meeting_id"),
        "MEETING_UPDATED": ("meeting_recipients", "meeting_id"),
        "NOTICE_PUBLISHED": ("notice_recipients", "notice_id"),
    }
    if event not in sources:
        raise ValueError("Unsupported snapshot notification")
    table, column = sources[event]
    conn.execute(
        text(f"""
        INSERT INTO notifications(recipient_user_id,notification_type,title,body,reference_type,
          reference_id,push_status,dedupe_key)
        SELECT user_id,:event,'YRC update',:body,'OPERATION',:reference,'NOT_REQUIRED',
          :prefix||user_id||':'||CAST(:version AS text)
        FROM {table} WHERE {column}=:reference ON CONFLICT(dedupe_key) DO NOTHING
    """),
        {
            "event": event,
            "body": TEMPLATES[event],
            "reference": reference,
            "version": version,
            "prefix": f"{event}:{reference}:",
        },
    )
