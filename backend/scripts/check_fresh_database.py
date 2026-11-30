"""Apply real Alembic migrations only to an explicitly empty CI/test database."""
import argparse
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text

from yrc.core.config import get_settings
from yrc.core.db import SCHEMA_REVISION


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--isolated-schema', action='store_true',
                        help='Use a fresh temporary schema; preserve existing database contents')
    args = parser.parse_args()
    settings = get_settings()
    if settings.environment != "test" or os.environ.get("YRC_ALLOW_TEST_DATABASE") != "1":
        raise RuntimeError("Fresh-database validation requires explicit test configuration")
    engine = create_engine(settings.database_url, hide_parameters=True)
    try:
        if args.isolated_schema:
            isolated(engine)
            return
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


def isolated(engine):
    from alembic import command
    from alembic.config import Config

    schema = 'yrc_fresh_' + uuid4().hex
    with engine.begin() as conn:
        version = int(conn.execute(text('SHOW server_version_num')).scalar_one())
        if version // 10000 != 16:
            raise RuntimeError('This validation job requires PostgreSQL 16')
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = create_engine(engine.url, hide_parameters=True,
                           connect_args={'options': f'-csearch_path={schema}'})
    try:
        cfg = Config(str(Path(__file__).resolve().parents[1] / 'alembic.ini'))
        with scoped.begin() as conn:
            cfg.attributes['connection'] = conn
            command.upgrade(cfg, 'head')
            revision = conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
            if revision != SCHEMA_REVISION:
                raise RuntimeError('Fresh schema revision does not match application')
        print(f'Fresh isolated-schema Alembic migration passed: {revision}; '
              'existing database tables preserved', flush=True)
    finally:
        scoped.dispose()
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


if __name__ == "__main__":
    main()
