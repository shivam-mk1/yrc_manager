from sqlalchemy import Connection, text

from yrc.modules.access.policy import Principal
from yrc.modules.requests.transitions import ELIGIBLE_REQUESTS


def sensitive_access(conn: Connection, actor: Principal, request) -> bool:
    if not actor.can("request.view"):
        return False
    if actor.user_id == request["created_by_user_id"]:
        return True
    if actor.can("request.manage") and actor.manages_domain(request["domain_id"]):
        return True
    # Participation never changes role grants or grants access to other requests.
    if actor.role != "Volunteer" or not actor.can("request.participate") \
            or request["domain_id"] not in actor.domain_ids \
            or request["status"] not in ELIGIBLE_REQUESTS:
        return False
    return conn.execute(text("""
        SELECT 1 FROM request_volunteers WHERE request_id=:request AND volunteer_user_id=:user
          AND participation_status IN ('ACKNOWLEDGED','WORKING','DONOR_FOUND')
    """), {"request": request["id"], "user": actor.user_id}).scalar_one_or_none() is not None
