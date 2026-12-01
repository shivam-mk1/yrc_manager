"""Real PostgreSQL only. Each test owns a randomly named schema, never existing tables."""
import os
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture
def api(monkeypatch, tmp_path):
    url = os.environ.get("YRC_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set YRC_TEST_DATABASE_URL to a disposable PostgreSQL database")
    if os.environ.get("YRC_ALLOW_TEST_DATABASE") != "1":
        pytest.fail("Set YRC_ALLOW_TEST_DATABASE=1 to authorize creating test schemas")
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text

    from yrc.cli import create_member
    from yrc.core.config import get_settings
    from yrc.core.db import get_engine
    from yrc.main import create_app
    from yrc.modules.access.policy import ROLE_LEVELS
    from yrc.modules.files.storage import LocalStorage, get_storage

    schema = "yrc_test_" + uuid4().hex
    admin_engine = create_engine(url)
    with admin_engine.begin() as conn:
        # Keep the extension out of the disposable schema, for parallel tests.
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public"))
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    # Exclude public: missing test tables must never fall back to real application tables.
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        cfg = Config(str(Path(__file__).parents[2] / "alembic.ini"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
        accounts = {}
        with engine.begin() as conn:
            for role in ROLE_LEVELS:
                email = role.lower().replace(" ", ".") + "@example.org"
                user_id = create_member(conn, name=f"Test {role}", email=email,
                                        phone="+910000000000", role=role,
                                        password="test-only-passphrase")
                accounts[role] = {"id": user_id, "email": email}
            domain_id = conn.execute(text("SELECT id FROM domains LIMIT 1")).scalar_one()
        for name, value in {"YRC_DATABASE_URL": url, "YRC_ENVIRONMENT": "test",
                            "YRC_ENABLE_API_DOCS": "true", "YRC_LOGIN_ATTEMPTS": "5",
                            "YRC_PUBLIC_MEDIA_BACKEND": "disabled"}.items():
            monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        app = create_app()
        storage = LocalStorage(str(tmp_path / "private"))
        app.dependency_overrides[get_engine] = lambda: engine
        app.dependency_overrides[get_storage] = lambda: storage
        with TestClient(app) as client:
            yield {"client": client, "engine": engine, "app": app,
                   "accounts": accounts, "domain_id": str(domain_id), "storage": storage}
    finally:
        get_settings.cache_clear()
        engine.dispose()
        with admin_engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()
