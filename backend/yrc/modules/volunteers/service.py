from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal, can_manage_user
from yrc.modules.audit.repository import append_audit
from yrc.modules.volunteers import repository as repo
from yrc.modules.volunteers.contracts import (
    Assignment,
    AssignmentPage,
    Member,
    MemberPage,
    MembershipUpdate,
    Window,
    WindowCreate,
    WindowPage,
    WindowUpdate,
)


def require(actor: Principal, permission: str):
    if not actor.can(permission):
        raise ServiceError(403, "Permission denied")


def scope(conn, actor, domain, permission="volunteers.view"):
    require(actor, permission)
    if (
        not actor.manages_domain(domain)
        or not conn.execute(
            text("SELECT 1 FROM domains WHERE id=:id AND is_active"), {"id": domain}
        ).scalar_one_or_none()
    ):
        raise ServiceError(404, "Domain not found")


def listing(
    engine: Engine,
    actor: Principal,
    domain: UUID,
    search: str,
    active: bool | None,
    membership: bool | None,
    limit: int,
    offset: int,
    target=None,
) -> MemberPage:
    with engine.connect() as conn:
        scope(conn, actor, domain)
        items = [
            Member(**r)
            for r in repo.members(
                conn,
                {
                    "domain": domain,
                    "search": "%" + search.strip() + "%",
                    "active": active,
                    "membership": membership,
                    "limit": limit,
                    "offset": offset,
                    "target": target,
                },
            )
        ]
        counts = (
            conn.execute(
                text("""
          SELECT COUNT(*) FILTER(WHERE u.is_active AND ud.is_active) AS active,
           COUNT(*) FILTER(WHERE NOT(u.is_active AND ud.is_active)) AS inactive
          FROM user_domains ud JOIN users u ON u.id=ud.user_id JOIN roles r ON r.id=u.role_id
          WHERE ud.domain_id=:domain AND r.name='Volunteer'
        """),
                {"domain": domain},
            )
            .mappings()
            .one()
        )
        return MemberPage(
            items=items,
            active_count=counts["active"],
            inactive_count=counts["inactive"],
            limit=limit,
            offset=offset,
        )


def detail(engine, actor, domain, target) -> Member:
    page = listing(engine, actor, domain, "", None, None, 1, 0, target)
    if not page.items:
        raise ServiceError(404, "Volunteer not found")
    return page.items[0]


def membership(engine, actor, domain, target, data: MembershipUpdate) -> Member:
    require(actor, "volunteers.membership.manage")
    with engine.begin() as conn:
        scope(conn, actor, domain)
        user = (
            conn.execute(
                text("""
          SELECT u.id,u.is_active,r.name AS role FROM users u JOIN roles r ON r.id=u.role_id
          WHERE u.id=:id FOR UPDATE OF u
        """),
                {"id": target},
            )
            .mappings()
            .first()
        )
        if user is None or user["role"] != "Volunteer":
            raise ServiceError(404, "Volunteer not found")
        if not can_manage_user(actor, target, user["role"]):
            raise ServiceError(403, "Account administration permission required")
        if data.is_active and not user["is_active"]:
            raise ServiceError(422, "Inactive account cannot receive membership")
        old = (
            conn.execute(
                text("""
          SELECT * FROM user_domains WHERE user_id=:user AND domain_id=:domain FOR UPDATE
        """),
                {"user": target, "domain": domain},
            )
            .mappings()
            .first()
        )
        if (old["version"] if old else 0) != data.version:
            raise ServiceError(409, "Membership version conflict")
        if old and old["is_active"] == data.is_active:
            raise ServiceError(409, "Membership state unchanged")
        params = {
            "user": target,
            "domain": domain,
            "actor": actor.user_id,
            "active": data.is_active,
        }
        if old:
            version = conn.execute(
                text("""
              UPDATE user_domains SET is_active=:active,changed_by_user_id=:actor,
               activated_at=CASE WHEN :active THEN NOW() ELSE activated_at END,
               deactivated_at=CASE WHEN :active THEN NULL ELSE NOW() END
              WHERE user_id=:user AND domain_id=:domain RETURNING version
            """),
                params,
            ).scalar_one()
        else:
            version = conn.execute(
                text("""
              INSERT INTO user_domains(user_id,domain_id,is_active,activated_at,deactivated_at,
                changed_by_user_id) VALUES (:user,:domain,:active,
                  CASE WHEN :active THEN NOW() ELSE NULL END,
                  CASE WHEN :active THEN NULL ELSE NOW() END,:actor) RETURNING version
            """),
                params,
            ).scalar_one()
        conn.execute(
            text("""
          INSERT INTO membership_history(user_id,domain_id,actor_user_id,is_active,version)
          VALUES (:user,:domain,:actor,:active,:version)
        """),
            {**params, "version": version},
        )
        append_audit(
            conn,
            actor.user_id,
            "volunteers.membership",
            "user",
            target,
            {"domain_id": str(domain), "is_active": data.is_active, "version": version},
        )
    return detail(engine, actor, domain, target)


def self_permission(actor):
    require(actor, "volunteers.availability.own")
    if actor.role != "Volunteer":
        raise ServiceError(403, "Volunteer self-service required")


def windows(engine, actor, limit, offset, target=None, domain=None) -> WindowPage:
    with engine.connect() as conn:
        if target is None:
            self_permission(actor)
            target = actor.user_id
        else:
            scope(conn, actor, domain, "volunteers.availability.view")
            found = conn.execute(
                text("""
              SELECT 1 FROM user_domains ud JOIN users u ON u.id=ud.user_id
              JOIN roles r ON r.id=u.role_id WHERE ud.user_id=:user AND ud.domain_id=:domain
               AND r.name='Volunteer'
            """),
                {"user": target, "domain": domain},
            ).scalar_one_or_none()
            if not found:
                raise ServiceError(404, "Volunteer not found")
        rows = conn.execute(
            text("""
          SELECT * FROM volunteer_availability WHERE user_id=:user
          ORDER BY starts_at DESC,id LIMIT :limit OFFSET :offset
        """),
            {"user": target, "limit": limit, "offset": offset},
        ).mappings()
        return WindowPage(items=[Window(**r) for r in rows], limit=limit, offset=offset)


def save_window(engine, actor, data: WindowCreate | WindowUpdate, window_id=None) -> Window:
    self_permission(actor)
    if data.starts_at <= datetime.now(UTC):
        raise ServiceError(422, "Availability must start in the future")
    with engine.begin() as conn:
        conn.execute(
            text("SELECT id FROM users WHERE id=:id FOR UPDATE"), {"id": actor.user_id}
        ).scalar_one()
        if window_id:
            old = (
                conn.execute(
                    text("""
              SELECT * FROM volunteer_availability WHERE id=:id AND user_id=:user FOR UPDATE
            """),
                    {"id": window_id, "user": actor.user_id},
                )
                .mappings()
                .first()
            )
            if old is None:
                raise ServiceError(404, "Availability not found")
            if old["version"] != data.version:
                raise ServiceError(409, "Availability version conflict")
            if old["starts_at"] <= datetime.now(UTC) or old["status"] == "CANCELLED":
                raise ServiceError(409, "Historical availability cannot change")
        params = {
            "id": window_id,
            "user": actor.user_id,
            "starts": data.starts_at,
            "ends": data.ends_at,
            "status": data.status,
        }
        overlap = conn.execute(
            text("""
          SELECT 1 FROM volunteer_availability WHERE user_id=:user AND status<>'CANCELLED'
            AND (CAST(:id AS uuid) IS NULL OR id<>:id)
            AND tstzrange(starts_at,ends_at,'[)') && tstzrange(:starts,:ends,'[)') LIMIT 1
        """),
            params,
        ).scalar_one_or_none()
        if overlap and data.status != "CANCELLED":
            raise ServiceError(409, "Availability overlaps an existing window")
        if window_id:
            statement = """UPDATE volunteer_availability SET starts_at=:starts,ends_at=:ends,
              status=:status WHERE id=:id RETURNING *"""
        else:
            statement = """INSERT INTO volunteer_availability(user_id,starts_at,ends_at,status)
              VALUES (:user,:starts,:ends,:status) RETURNING *"""
        row = conn.execute(text(statement), params).mappings().one()
        conn.execute(
            text("""
          INSERT INTO availability_history(availability_id,actor_user_id,starts_at,ends_at,
            status,version) VALUES (:id,:user,:starts,:ends,:status,:version)
        """),
            {**params, "id": row["id"], "version": row["version"]},
        )
        append_audit(
            conn,
            actor.user_id,
            "volunteers.availability",
            "availability",
            row["id"],
            {"status": data.status, "version": row["version"]},
        )
        return Window(**row)


def assignments(engine, actor, limit, offset, starts=None, ends=None) -> AssignmentPage:
    require(actor, "assignments.own")
    if starts and ends and ends <= starts:
        raise ServiceError(422, "End must follow start")
    with engine.connect() as conn:
        return AssignmentPage(
            items=[
                Assignment(**r)
                for r in repo.assignment_rows(conn, actor.user_id, limit, offset, starts, ends)
            ],
            limit=limit,
            offset=offset,
        )
