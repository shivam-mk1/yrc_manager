"""Real forward-upgrade fixtures isolated from existing database schemas."""

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text


@contextmanager
def previous_revision(api, revision):
    schema = "yrc_upgrade_" + uuid4().hex
    with api["engine"].begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        api["engine"].url, hide_parameters=True, connect_args={"options": f"-csearch_path={schema}"}
    )
    try:
        cfg = Config(str(Path(__file__).parents[2] / "alembic.ini"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, revision)
        yield engine, cfg
    finally:
        engine.dispose()
        with api["engine"].begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
