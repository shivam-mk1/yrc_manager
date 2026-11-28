"""Apply real Alembic migrations only to an explicitly empty CI/test database."""
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

from yrc.core.config import get_settings
from yrc.core.db import SCHEMA_REVISION


def main() -> None:
    settings = get_settings()
    if settings.environment != "test" or os.environ.get("YRC_ALLOW_TEST_DATABASE") != "1":
        raise RuntimeError("Fresh-database validation requires explicit test configuration")
    engine = create_engine(settings.database_url, hide_parameters=True)
    try:
        with engine.connect() as conn:
            version = int(conn.execute(text("SHOW server_version_num")).scalar_one())
            if version // 10000 != 16:
                raise RuntimeError("This validation job requires PostgreSQL 16")
            tables = conn.execute(text("""
                SELECT COUNT(*) FROM information_schema.tables
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
            """)).scalar_one()
            if tables:
                raise RuntimeError("Database is not completely fresh; refusing to migrate it")
        print("Confirmed PostgreSQL 16 with no user tables", flush=True)
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=Path(__file__).resolve().parents[1], check=True,
        )
        with engine.connect() as conn:
            revisions = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
            if revisions != {SCHEMA_REVISION}:
                raise RuntimeError("Migrated database revision does not match the API")
        print(f"Fresh-database Alembic upgrade succeeded: {SCHEMA_REVISION}", flush=True)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
