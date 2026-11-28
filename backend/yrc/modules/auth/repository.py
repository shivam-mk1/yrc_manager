from sqlalchemy import Connection, text


def account_by_email(conn: Connection, email: str):
    return conn.execute(text("""
        SELECT u.id, u.password_hash, u.is_active FROM users u
        WHERE LOWER(u.login_email) = :email
    """), {"email": email}).mappings().first()


def reserve_login_attempt(conn: Connection, digest: str, window: int) -> int:
    # Atomic upsert serializes concurrent attempts even across API instances.
    return conn.execute(text("""
        INSERT INTO login_throttles(identity_hash, attempts) VALUES (:digest, 1)
        ON CONFLICT (identity_hash) DO UPDATE SET
            attempts = CASE WHEN login_throttles.window_started_at
                < NOW() - (:window * INTERVAL '1 second') THEN 1
                ELSE login_throttles.attempts + 1 END,
            window_started_at = CASE WHEN login_throttles.window_started_at
                < NOW() - (:window * INTERVAL '1 second') THEN NOW()
                ELSE login_throttles.window_started_at END
        RETURNING attempts
    """), {"digest": digest, "window": window}).scalar_one()
