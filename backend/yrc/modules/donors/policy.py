from sqlalchemy import Connection, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal
from yrc.modules.requests.policy import sensitive_access


def require(actor: Principal, permission: str) -> None:
    if not actor.can(permission):
        raise ServiceError(403, "Permission denied")


def manages(actor: Principal, domain_id) -> bool:
    # Existing Principal defines global administrative/Coordinator scope. No new hierarchy.
    return actor.manages_domain(domain_id)


def donor_access(conn: Connection, actor: Principal, donor, request_id=None) -> bool:
    if donor["member_user_id"] == actor.user_id:
        return True
    if actor.can("donor.manage") and manages(actor, donor["domain_id"]):
        return True
    if request_id is not None:
        request = conn.execute(text("""
            SELECT r.* FROM blood_requests r WHERE r.id=:request AND EXISTS(
                SELECT 1 FROM request_donor_matches
                WHERE request_id=r.id AND donor_profile_id=:donor)
        """), {"request": request_id, "donor": donor["id"]}).mappings().first()
        return request is not None and sensitive_access(conn, actor, request)
    return False


def donation_access(actor: Principal, donation) -> bool:
    return donation["recorded_by_user_id"] == actor.user_id \
        or donation["self_donor_user_id"] == actor.user_id \
        or (manages(actor, donation["domain_id"]) and (
            actor.can("donor.manage")
            or (actor.can("request.manage") and actor.can("request.view"))))
