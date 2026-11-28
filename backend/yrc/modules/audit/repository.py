import json
from uuid import UUID

from sqlalchemy import Connection, text


def append_audit(
    conn: Connection, actor_id: UUID | None, action: str,
    entity_type: str, entity_id: UUID | None, metadata: dict | None = None,
) -> None:
    """Only pass non-sensitive IDs, states or field names; never request payloads."""
    conn.execute(text("""
        INSERT INTO audit_logs(actor_user_id, action, entity_type, entity_id, after_data)
        VALUES (:actor, :action, :entity, :id, CAST(:metadata AS jsonb))
    """), {
        "actor": actor_id, "action": action, "entity": entity_type,
        "id": entity_id, "metadata": json.dumps(metadata or {}),
    })
