from uuid import UUID

from sqlalchemy import Connection, Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.notifications.contracts import Notification, NotificationPage, UnreadCount

_COLUMNS = """
    id,notification_type,title,body,reference_type,reference_id,created_at,read_at,push_status
"""


def notify_tag(conn: Connection, activity_id: int, request_id: UUID,
               recipient_id: UUID, event: str) -> None:
    if event not in {"TAGGED", "TAG_REMOVED"}:
        raise ValueError("Unsupported tag notification")
    body = "You have been tagged on a blood request." if event == "TAGGED" \
        else "Your tag on a blood request has been removed."
    conn.execute(text("""
        INSERT INTO notifications(recipient_user_id,notification_type,title,body,
            reference_type,reference_id,push_status,request_activity_id)
        VALUES (:recipient,:type,'Blood request assignment',:body,
            'BLOOD_REQUEST',:request,'NOT_REQUIRED',:event)
    """), {"recipient": recipient_id, "type": f"REQUEST_{event}", "body": body,
           "request": request_id, "event": activity_id})


def list_notifications(engine: Engine, actor: Principal, limit: int, offset: int,
                       unread_only: bool) -> NotificationPage:
    with engine.connect() as conn:
        rows = conn.execute(text(f"""
            SELECT {_COLUMNS} FROM notifications WHERE recipient_user_id=:user
                AND (NOT :unread OR read_at IS NULL)
            ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset
        """), {"user": actor.user_id, "limit": limit, "offset": offset,
               "unread": unread_only}).mappings()
        return NotificationPage(items=[Notification(**r) for r in rows], limit=limit, offset=offset)


def unread_count(engine: Engine, actor: Principal) -> UnreadCount:
    with engine.connect() as conn:
        count = conn.execute(text("""
            SELECT COUNT(*) FROM notifications WHERE recipient_user_id=:user AND read_at IS NULL
        """), {"user": actor.user_id}).scalar_one()
        return UnreadCount(unread_count=count)


def get_notification(engine: Engine, actor: Principal, notification_id: UUID) -> Notification:
    with engine.connect() as conn:
        row = conn.execute(text(f"""
            SELECT {_COLUMNS} FROM notifications WHERE id=:id AND recipient_user_id=:user
        """), {"id": notification_id, "user": actor.user_id}).mappings().first()
        if row is None:
            raise ServiceError(404, "Notification not found")
        return Notification(**row)


def mark_read(engine: Engine, actor: Principal, notification_id: UUID) -> Notification:
    with engine.begin() as conn:
        row = conn.execute(text(f"""
            UPDATE notifications SET read_at=COALESCE(read_at,NOW())
            WHERE id=:id AND recipient_user_id=:user RETURNING {_COLUMNS}
        """), {"id": notification_id, "user": actor.user_id}).mappings().first()
        if row is None:
            raise ServiceError(404, "Notification not found")
        return Notification(**row)
