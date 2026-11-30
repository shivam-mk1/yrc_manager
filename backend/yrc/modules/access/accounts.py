"""Re-evaluate durable-job authority;never authenticate or issue a session/token."""

from sqlalchemy import text

from yrc.modules.access.policy import Principal


def authority_for_user(conn, user_id):
    user = (
        conn.execute(
            text("""SELECT u.id,r.name AS role FROM users u JOIN roles r ON r.id=u.role_id
      WHERE u.id=:id AND u.is_active"""),
            {"id": user_id},
        )
        .mappings()
        .first()
    )
    if user is None:
        return None
    permissions = (
        conn.execute(
            text("""SELECT rp.permission_key FROM role_permissions rp
      JOIN users u ON u.role_id=rp.role_id WHERE u.id=:id"""),
            {"id": user_id},
        )
        .scalars()
        .all()
    )
    domains = (
        conn.execute(
            text("""SELECT ud.domain_id FROM user_domains ud JOIN domains d ON d.id=ud.domain_id
      WHERE ud.user_id=:id AND ud.is_active AND d.is_active"""),
            {"id": user_id},
        )
        .scalars()
        .all()
    )
    # A durable job has no HTTP session;session_id is an internal placeholder only,
    # matching existing invitation issuer-policy evaluation. No token is created.
    return Principal(user_id, user_id, user["role"], frozenset(permissions), frozenset(domains))
