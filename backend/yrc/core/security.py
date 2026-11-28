import hashlib
import secrets

from pwdlib import PasswordHash

password_hasher = PasswordHash.recommended()
# Equal-cost verification for unknown accounts, initialized once per process.
dummy_hash = password_hasher.hash(secrets.token_urlsafe(32))


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, token_digest(token)


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, encoded: str | None) -> bool:
    # Even a provisioned account without a password must consume a hash verification.
    try:
        result = password_hasher.verify(password, encoded or dummy_hash)
        return result and encoded is not None
    except (ValueError, TypeError):
        return False
