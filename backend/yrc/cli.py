"""Local operator commands. Passwords are read from a terminal, never argv/env."""
import argparse
import getpass
import secrets

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import text

from yrc.core.config import get_settings
from yrc.core.db import get_engine
from yrc.core.security import hash_password
from yrc.modules.access.policy import ROLE_LEVELS
from yrc.modules.audit.repository import append_audit
from yrc.modules.auth.contracts import InvitationAccept


def create_member(conn, *, name, email, phone, role, password):
    person = conn.execute(text("""
        INSERT INTO people(full_name, email, phone) VALUES (:name, :email, :phone) RETURNING id
    """), {"name": name, "email": email, "phone": phone}).scalar_one()
    user = conn.execute(text("""
        INSERT INTO users(person_id, login_email, role_id, password_hash)
        SELECT :person, :email, r.id, :password FROM roles r WHERE name = :role RETURNING id
    """), {"person": person, "email": email, "role": role,
           "password": hash_password(password)}).scalar_one()
    conn.execute(text("""
        INSERT INTO user_domains(user_id, domain_id)
        SELECT :user, id FROM domains WHERE name = 'Blood Donation'
    """), {"user": user})
    append_audit(conn, user, "users.bootstrap", "user", user, {"role": role})
    return user


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    bootstrap = sub.add_parser("bootstrap", help="Create the first Super Admin once")
    bootstrap.add_argument("--email", required=True)
    bootstrap.add_argument("--name", required=True)
    bootstrap.add_argument("--phone", required=True)
    sub.add_parser("seed-development", help="Create synthetic role accounts in an empty dev DB")
    args = parser.parse_args()
    settings = get_settings()
    if args.command == "seed-development" and settings.environment != "development":
        parser.error("Development seed is disabled outside development")
    accounts = []
    if args.command == "bootstrap":
        email = str(TypeAdapter(EmailStr).validate_python(args.email)).lower()
        password = getpass.getpass("New Super Admin password (minimum 12 characters): ")
        if password != getpass.getpass("Confirm password: "):
            parser.error("Passwords differ")
        validated = InvitationAccept(token="x" * 43, password=password,
                                     full_name=args.name, phone=args.phone, is_student=False)
        accounts.append((validated.full_name, email, validated.phone, "Super Admin", password))
    else:
        for role in ROLE_LEVELS:
            email = f"{role.lower().replace(' ', '.')}@example.org"
            accounts.append((f"Synthetic {role}", email, "+910000000000", role,
                             secrets.token_urlsafe(24)))
    with get_engine().begin() as conn:
        conn.execute(text("LOCK TABLE users IN EXCLUSIVE MODE"))
        if conn.execute(text("SELECT EXISTS(SELECT 1 FROM users)")).scalar_one():
            parser.error("Bootstrap/seed requires an empty users table; use invitations afterwards")
        for name, email, phone, role, password in accounts:
            create_member(conn, name=name, email=email, phone=phone, role=role, password=password)
    if args.command == "seed-development":
        print("Synthetic development accounts. Keep this output private:")
        for _, email, _, role, password in accounts:
            print(f"{role}: {email} / {password}")
    else:
        print("Super Admin created. Provision other members using authenticated invitations.")


if __name__ == "__main__":
    main()
