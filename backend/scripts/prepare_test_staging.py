"""CI-only second DB on the existing temporary PostgreSQL service;never drop/overwrite."""

import os

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url


def main():
    if (
        os.environ.get("YRC_ENVIRONMENT") != "test"
        or os.environ.get("YRC_ALLOW_TEST_DATABASE") != "1"
    ):
        raise RuntimeError("Explicit test configuration required")
    source = make_url(os.environ["YRC_TEST_DATABASE_URL"])
    target = make_url(os.environ["YRC_TEST_STAGING_DATABASE_URL"])
    if (
        source.database != "yrc_ci_clean"
        or target.database != "yrc_ci_staging"
        or source.host != "127.0.0.1"
    ):
        raise RuntimeError("This provisioning command is restricted to temporary CI databases")
    with psycopg.connect(
        host=source.host,
        port=source.port,
        dbname=source.database,
        user=source.username,
        password=source.password,
        autocommit=True,
    ) as conn:
        row = conn.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=%s", (target.database,)
        ).fetchone()
        if row is None:
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(target.database), sql.Identifier(source.username)
                )
            )
        elif row[0] != source.username:
            raise RuntimeError("Existing staging database owner mismatch;no changes made")
    print(
        "Dedicated temporary CI staging database provisioned/reused without destructive operations"
    )


if __name__ == "__main__":
    main()
