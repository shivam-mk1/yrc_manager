"""Shared explicit permission/domain checks for new operational modules."""

from sqlalchemy import text

from yrc.core.errors import ServiceError


def require(actor, permission):
    if not actor.can(permission):
        raise ServiceError(403, "Permission denied")


def domain(conn, actor, domain_id, permission, *, manager=True):
    require(actor, permission)
    allowed = (
        actor.manages_domain(domain_id)
        if manager
        else (
            domain_id in actor.domain_ids
            or actor.can(permission.replace(".view", ".manage"))
            and actor.manages_domain(domain_id)
        )
    )
    if (
        not allowed
        or not conn.execute(
            text("SELECT 1 FROM domains WHERE id=:id AND is_active"), {"id": domain_id}
        ).scalar_one_or_none()
    ):
        raise ServiceError(404, "Resource not found")


def volunteer(conn, user_id, domain_id):
    if not conn.execute(
        text("""
        SELECT 1 FROM users u JOIN roles r ON r.id=u.role_id
        JOIN user_domains ud ON ud.user_id=u.id WHERE u.id=:user AND u.is_active
          AND r.name='Volunteer' AND ud.is_active AND ud.domain_id=:domain FOR SHARE OF u,ud
    """),
        {"user": user_id, "domain": domain_id},
    ).scalar_one_or_none():
        raise ServiceError(422, "Active domain Volunteer required")


def version(row, expected):
    if row["version"] != expected:
        raise ServiceError(409, "Version conflict")
