from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine, text

from yrc.core.config import Settings
from yrc.core.errors import ServiceError
from yrc.core.security import hash_password, new_token, token_digest, verify_password
from yrc.modules.access.policy import Principal, can_assign_role
from yrc.modules.audit.repository import append_audit
from yrc.modules.auth import repository
from yrc.modules.auth.contracts import InvitationAccept, InvitationCreate, Login


def login(engine: Engine, settings: Settings, data: Login) -> dict:
    email = str(data.email).strip().lower()
    digest = token_digest(email)
    # Commit failed-attempt reservations independently of credential validation.
    with engine.begin() as conn:
        attempts = repository.reserve_login_attempt(conn, digest, settings.login_window_seconds)
    if attempts > settings.login_attempts:
        raise ServiceError(429, "Too many attempts; try again after the login window")
    with engine.connect() as conn:
        account = repository.account_by_email(conn, email)
    valid = verify_password(data.password, account["password_hash"] if account else None)
    if not valid or not account or not account["is_active"]:
        raise ServiceError(401, "Invalid email or password")
    token, hashed = new_token()
    expires = datetime.now(UTC) + timedelta(hours=settings.session_hours)
    with engine.begin() as conn:
        # Recheck under lock: deactivation/password changes cannot race issuance.
        current = conn.execute(text("""
            SELECT is_active, password_hash FROM users WHERE id = :id FOR UPDATE
        """), {"id": account["id"]}).mappings().one()
        if not current["is_active"] or current["password_hash"] != account["password_hash"]:
            raise ServiceError(401, "Invalid email or password")
        conn.execute(text("""
            INSERT INTO auth_sessions(user_id, token_hash, expires_at)
            VALUES (:user, :hash, :expires)
        """), {"user": account["id"], "hash": hashed, "expires": expires})
        conn.execute(text("UPDATE users SET last_login_at = NOW() WHERE id = :id"),
                     {"id": account["id"]})
        conn.execute(text("DELETE FROM login_throttles WHERE identity_hash = :digest"),
                     {"digest": digest})
        append_audit(conn, account["id"], "auth.login", "user", account["id"])
    return {"access_token": token, "token_type": "bearer", "expires_at": expires}


def logout(engine: Engine, actor: Principal) -> None:
    with engine.begin() as conn:
        conn.execute(text("UPDATE auth_sessions SET revoked_at = NOW() WHERE id = :id"),
                     {"id": actor.session_id})
        append_audit(conn, actor.user_id, "auth.logout", "session", actor.session_id)


def invite(engine: Engine, settings: Settings, actor: Principal, data: InvitationCreate) -> dict:
    if not actor.can("users.manage") or not can_assign_role(actor, data.role):
        raise ServiceError(403, "You cannot provision this role")
    token, hashed = new_token()
    email = str(data.email).lower()
    expires = datetime.now(UTC) + timedelta(hours=settings.invite_hours)
    with engine.begin() as conn:
        domain = conn.execute(text("SELECT id FROM domains WHERE id = :id AND is_active"),
                              {"id": data.domain_id}).scalar_one_or_none()
        if domain is None:
            raise ServiceError(422, "Active domain required")
        if repository.account_by_email(conn, email):
            raise ServiceError(409, "Account already exists")
        # Expired or replaced invitations are explicitly revoked; tokens cannot be reused.
        conn.execute(text("""
            UPDATE member_invitations SET revoked_at = NOW()
            WHERE login_email = :email AND accepted_at IS NULL AND revoked_at IS NULL
        """), {"email": email})
        invite_id = conn.execute(text("""
            INSERT INTO member_invitations
                (login_email, role_id, domain_id, token_hash, invited_by_user_id, expires_at)
            SELECT :email, r.id, :domain, :hash, :actor, :expires
            FROM roles r WHERE r.name = :role RETURNING id
        """), {"email": email, "domain": domain, "hash": hashed,
               "actor": actor.user_id, "expires": expires, "role": data.role}).scalar_one()
        append_audit(conn, actor.user_id, "auth.invite", "invitation", invite_id,
                     {"role": data.role, "domain_id": str(domain)})
    # Administrator shares this single-use token privately. No implicit email sending.
    return {"id": invite_id, "invitation_token": token, "expires_at": expires}


def accept_invitation(engine: Engine, data: InvitationAccept) -> UUID:
    encoded = hash_password(data.password)
    with engine.begin() as conn:
        invitation = conn.execute(text("""
            SELECT i.*, r.name AS role FROM member_invitations i
            JOIN roles r ON r.id = i.role_id
            WHERE token_hash = :digest AND accepted_at IS NULL AND revoked_at IS NULL
                AND expires_at > NOW() FOR UPDATE OF i
        """), {"digest": token_digest(data.token)}).mappings().first()
        if invitation is None:
            raise ServiceError(400, "Invitation invalid, expired or already used")
        # Issuer authority is evaluated again at acceptance, not frozen into the invite.
        issuer = conn.execute(text("""
            SELECT u.id, u.is_active, r.name AS role FROM users u
            JOIN roles r ON r.id = u.role_id WHERE u.id = :id FOR UPDATE OF u
        """), {"id": invitation["invited_by_user_id"]}).mappings().one()
        grants = conn.execute(text("""
            SELECT rp.permission_key FROM role_permissions rp
            JOIN users u ON u.role_id = rp.role_id WHERE u.id = :id
        """), {"id": issuer["id"]}).scalars().all()
        issuer_actor = Principal(issuer["id"], issuer["id"], issuer["role"],
                                 frozenset(grants), frozenset())
        domain_active = conn.execute(text("SELECT is_active FROM domains WHERE id = :id"),
                                     {"id": invitation["domain_id"]}).scalar_one()
        if not issuer["is_active"] or not domain_active or not issuer_actor.can("users.manage") \
                or not can_assign_role(issuer_actor, invitation["role"]):
            raise ServiceError(400, "Invitation is no longer authorized")
        person = conn.execute(text("""
            INSERT INTO people(full_name, email, phone, is_student, roll_number)
            VALUES (:name, :email, :phone, :student, :roll) RETURNING id
        """), {"name": data.full_name, "email": invitation["login_email"],
               "phone": data.phone, "student": data.is_student,
               "roll": data.roll_number}).scalar_one()
        user = conn.execute(text("""
            INSERT INTO users(person_id, role_id, login_email, password_hash)
            VALUES (:person, :role, :email, :password) RETURNING id
        """), {"person": person, "role": invitation["role_id"],
               "email": invitation["login_email"], "password": encoded}).scalar_one()
        conn.execute(text("INSERT INTO user_domains(user_id, domain_id) VALUES (:user, :domain)"),
                     {"user": user, "domain": invitation["domain_id"]})
        conn.execute(text("UPDATE member_invitations SET accepted_at = NOW() WHERE id = :id"),
                     {"id": invitation["id"]})
        append_audit(conn, user, "auth.invitation.accept", "user", user)
    return user
