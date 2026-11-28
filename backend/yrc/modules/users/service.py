from uuid import UUID

from sqlalchemy import Engine, text

from yrc.core.errors import ServiceError
from yrc.modules.access.policy import Principal, can_assign_role, can_manage_user
from yrc.modules.audit.repository import append_audit
from yrc.modules.users.contracts import RolePermissionsUpdate, UserUpdate


def update_user(engine: Engine, actor: Principal, user_id: UUID, data: UserUpdate) -> None:
    with engine.begin() as conn:
        target = conn.execute(text("""
            SELECT u.id, u.role_id, r.name AS role FROM users u
            JOIN roles r ON r.id = u.role_id WHERE u.id = :id FOR UPDATE OF u
        """), {"id": user_id}).mappings().first()
        if target is None:
            raise ServiceError(404, "User not found")
        if not can_manage_user(actor, user_id, target["role"]):
            raise ServiceError(403, "You cannot modify this account")
        if data.role is not None and not can_assign_role(actor, data.role):
            raise ServiceError(403, "You cannot assign this role")
        if data.role is not None:
            conn.execute(text("""
                UPDATE users SET role_id = (SELECT id FROM roles WHERE name = :role)
                WHERE id = :id
            """), {"role": data.role, "id": user_id})
        if data.is_active is not None:
            conn.execute(text("UPDATE users SET is_active = :active WHERE id = :id"),
                         {"active": data.is_active, "id": user_id})
        # Changing authority or account status invalidates every existing session.
        conn.execute(text("""
            UPDATE auth_sessions SET revoked_at = NOW()
            WHERE user_id = :id AND revoked_at IS NULL
        """), {"id": user_id})
        # Pending invitations must not revive when a deactivated administrator returns.
        conn.execute(text("""
            UPDATE member_invitations SET revoked_at = NOW()
            WHERE invited_by_user_id = :id AND accepted_at IS NULL AND revoked_at IS NULL
        """), {"id": user_id})
        append_audit(conn, actor.user_id, "users.update", "user", user_id,
                     {"fields": sorted(data.model_fields_set), "role": data.role,
                      "is_active": data.is_active})


def set_permissions(
    engine: Engine, actor: Principal, role_id: int, data: RolePermissionsUpdate,
) -> None:
    # Configurable grants never allow a non-system administrator to edit policy.
    if actor.role != "Super Admin" or not actor.can("permissions.manage"):
        raise ServiceError(403, "System permission administration required")
    with engine.begin() as conn:
        role = conn.execute(text("SELECT name FROM roles WHERE id = :id FOR UPDATE"),
                            {"id": role_id}).scalar_one_or_none()
        if role is None:
            raise ServiceError(404, "Role not found")
        if role == "Super Admin":
            raise ServiceError(409, "System role grants are protected against lockout")
        known = set(conn.execute(text("SELECT permission_key FROM permissions")).scalars())
        if not set(data.permissions) <= known:
            raise ServiceError(422, "Unknown permission")
        # Only Super Admin may hold system-policy or recovery authority.
        if set(data.permissions) & {"permissions.manage", "backup.manage"}:
            raise ServiceError(403, "System permissions are reserved for Super Admin")
        # Administrative authority is not delegated to operational roles by accident.
        if role not in {"YRC Admin"} and set(data.permissions) & {"users.manage", "roles.manage"}:
            raise ServiceError(403, "User administration is reserved for administrative roles")
        conn.execute(text("DELETE FROM role_permissions WHERE role_id = :id"), {"id": role_id})
        for permission in data.permissions:
            conn.execute(text("""
                INSERT INTO role_permissions(role_id, permission_key) VALUES (:id, :permission)
            """), {"id": role_id, "permission": permission})
        append_audit(conn, actor.user_id, "permissions.replace", "role", None,
                     {"role_id": role_id, "permissions": sorted(data.permissions),
                      "reason": data.reason})
