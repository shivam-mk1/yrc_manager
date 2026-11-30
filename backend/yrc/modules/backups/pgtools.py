"""Fixed-schema PostgreSQL tools with private credentials;no shell or API-supplied args."""

import os
import re
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from yrc.core.db import SCHEMA_REVISION

SAFE_CODES = {
    "CONFIG_ERROR",
    "LEASE_LOST",
    "TOOL_TIMEOUT",
    "SIZE_LIMIT",
    "PG_TOOL_FAILED",
    "PG_VERSION",
    "UNSAFE_TARGET",
    "STAGING_NOT_EMPTY",
    "INTEGRITY_FAILED",
    "STAGING_REVISION",
    "AUTHORITY_REVOKED",
    "PRE_BACKUP_FAILED",
    "STAGING_OUTCOME_UNKNOWN",
    "WORKER_UNAVAILABLE",
    "STORAGE_FAILED",
    "OPERATION_FAILED",
    "STORAGE_PROFILE_MISMATCH",
    "KEY_UNAVAILABLE",
    "RETENTION_FAILED",
    "LEASE_EXHAUSTED",
}


class BackupFailure(Exception):
    def __init__(self, code):
        self.code = code if code in SAFE_CODES else "OPERATION_FAILED"
        super().__init__(self.code)


def schema_name(value):
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", value):
        raise BackupFailure("CONFIG_ERROR")
    return value


@contextmanager
def pg_environment(url, work):
    url = make_url(url)
    if (
        url.drivername != "postgresql+psycopg"
        or not url.host
        or not url.database
        or not url.username
    ):
        raise BackupFailure("CONFIG_ERROR")

    def escape(value):
        value = str(value)
        if any(c in value for c in "\r\n\0"):
            raise BackupFailure("CONFIG_ERROR")
        return value.replace("\\", "\\\\").replace(":", "\\:")

    path = Path(work) / ("pgpass-" + os.urandom(8).hex())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as output:
            output.write(
                ":".join(
                    escape(v)
                    for v in [
                        url.host,
                        url.port or 5432,
                        url.database,
                        url.username,
                        url.password or "",
                    ]
                )
                + "\n"
            )
        env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL") if k in os.environ}
        env.update(
            PGHOST=url.host,
            PGPORT=str(url.port or 5432),
            PGDATABASE=url.database,
            PGUSER=url.username,
            PGPASSFILE=str(path),
            PGCONNECT_TIMEOUT="5",
        )
        for key, variable in [
            ("sslmode", "PGSSLMODE"),
            ("sslrootcert", "PGSSLROOTCERT"),
            ("sslcert", "PGSSLCERT"),
            ("sslkey", "PGSSLKEY"),
        ]:
            if key in url.query:
                env[variable] = str(url.query[key])
        yield env
    finally:
        path.unlink(missing_ok=True)


def run_tool(arguments, env, timeout, pulse, output_path=None, maximum=None):
    deadline = time.monotonic() + timeout
    process = subprocess.Popen(
        arguments,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        while process.poll() is None:
            if not pulse():
                raise BackupFailure("LEASE_LOST")
            if time.monotonic() > deadline:
                raise BackupFailure("TOOL_TIMEOUT")
            if (
                output_path
                and maximum
                and Path(output_path).exists()
                and Path(output_path).stat().st_size > maximum
            ):
                raise BackupFailure("SIZE_LIMIT")
            time.sleep(0.05)
        if process.returncode:
            raise BackupFailure("PG_TOOL_FAILED")
        if output_path and maximum and Path(output_path).stat().st_size > maximum:
            raise BackupFailure("SIZE_LIMIT")
        if not pulse():
            raise BackupFailure("LEASE_LOST")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


class PgDump:
    def __init__(self, url, schema="public", timeout=300, maximum=512 * 1024 * 1024):
        self.url = make_url(url)
        self.schema = schema_name(schema)
        self.timeout, self.maximum = timeout, maximum

    def dump(self, target, pulse=lambda: True):
        engine = create_engine(
            self.url,
            hide_parameters=True,
            connect_args={"connect_timeout": 5, "options": "-csearch_path=" + self.schema},
        )
        try:
            with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
                with conn.begin():
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                    if (
                        int(conn.execute(text("SHOW server_version_num")).scalar_one()) // 10000
                        != 16
                    ):
                        raise BackupFailure("PG_VERSION")
                    revision = conn.execute(
                        text("SELECT version_num FROM alembic_version")
                    ).scalar_one()
                    snapshot = conn.execute(text("SELECT pg_export_snapshot()")).scalar_one()
                    if not re.fullmatch(r"[A-Fa-f0-9-]+", snapshot):
                        raise BackupFailure("CONFIG_ERROR")
                    with pg_environment(self.url, Path(target).parent) as env:
                        # Pre-create private output;pg_dump truncates only this trusted file.
                        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                        os.close(fd)
                        run_tool(
                            [
                                "pg_dump",
                                "--format=custom",
                                "--no-owner",
                                "--no-privileges",
                                "--strict-names",
                                "--schema=" + self.schema,
                                "--snapshot=" + snapshot,
                                "--file=" + str(target),
                            ],
                            env,
                            self.timeout,
                            pulse,
                            target,
                            self.maximum,
                        )
                    return revision, self.schema
        finally:
            engine.dispose()


@dataclass(frozen=True)
class StagingResult:
    revision: str
    health: dict[str, int]


class PgStagingRestore:
    def __init__(self, source_url, target_url, schema="public", timeout=300, production=True):
        self.source_url, self.target_url = make_url(source_url), make_url(target_url)
        # Conservative even across different hosts/aliases:staging DB name must differ.
        if self.source_url.database == self.target_url.database:
            raise BackupFailure("UNSAFE_TARGET")
        self.schema = schema_name(schema)
        self.timeout, self.production = timeout, production

    def stage(self, archive, pulse=lambda: True, expected_revision=None):
        backend = Path(__file__).resolve().parents[3]
        cfg = Config(str(backend / "alembic.ini"))
        target = create_engine(
            self.target_url,
            hide_parameters=True,
            connect_args={"connect_timeout": 5, "options": "-csearch_path=" + self.schema},
        )
        try:
            with target.begin() as conn:
                existing = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM pg_class c JOIN pg_namespace n "
                        "ON n.oid=c.relnamespace WHERE n.nspname=:schema "
                        "AND c.relkind IN ('r','p','v','m','S')"
                    ),
                    {"schema": self.schema},
                ).scalar_one()
                if existing:
                    raise BackupFailure("STAGING_NOT_EMPTY")
                if self.production:
                    total = conn.execute(
                        text(
                            "SELECT COUNT(*) FROM information_schema.tables WHERE "
                            "table_schema NOT IN ('pg_catalog','information_schema')"
                        )
                    ).scalar_one()
                    if total:
                        raise BackupFailure("STAGING_NOT_EMPTY")
                namespace = bool(
                    conn.execute(
                        text("SELECT 1 FROM pg_namespace WHERE nspname=:schema"),
                        {"schema": self.schema},
                    ).scalar_one_or_none()
                )
                if not namespace:
                    # pg_restore -n selects objects, but does not create their namespace.
                    # Only a previously absent, fixed, validated schema is created.
                    conn.execute(text(f'CREATE SCHEMA "{self.schema}"'))
                    namespace = True
            with pg_environment(self.target_url, Path(archive).parent) as env:
                manifest = Path(archive).with_suffix(".toc")
                fd = os.open(manifest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as output:
                    listed = subprocess.run(
                        ["pg_restore", "--list", str(archive)],
                        env=env,
                        stdout=output,
                        stderr=subprocess.DEVNULL,
                        timeout=15,
                        check=False,
                    )
                if listed.returncode:
                    raise BackupFailure("INTEGRITY_FAILED")
                # Existing empty default public schema is safe;never drop it or any data.
                if namespace:
                    lines = []
                    for line in manifest.read_text().splitlines():
                        if re.search(r"\bSCHEMA - " + re.escape(self.schema) + r"\s", line):
                            continue
                        lines.append(line)
                    manifest.write_text("\n".join(lines) + "\n")
                run_tool(
                    [
                        "pg_restore",
                        "--single-transaction",
                        "--exit-on-error",
                        "--no-owner",
                        "--no-privileges",
                        "--schema=" + self.schema,
                        "--use-list=" + str(manifest),
                        "--dbname=" + self.target_url.database,
                        str(archive),
                    ],
                    env,
                    self.timeout,
                    pulse,
                )
            with target.begin() as conn:
                revision = conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                known = {r.revision for r in ScriptDirectory.from_config(cfg).walk_revisions()}
                if (
                    revision not in known
                    or expected_revision is not None
                    and revision != expected_revision
                ):
                    raise BackupFailure("STAGING_REVISION")
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                if (
                    conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                    != SCHEMA_REVISION
                ):
                    raise BackupFailure("STAGING_REVISION")
            if not pulse():
                raise BackupFailure("LEASE_LOST")
            self.http_probe(backend, Path(archive).parent, pulse)
            return StagingResult(
                SCHEMA_REVISION, {"live": 200, "ready": 200, "unauthenticated": 401}
            )
        finally:
            target.dispose()

    def http_probe(self, backend, work, pulse):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        scoped = self.target_url.update_query_dict({"options": "-csearch_path=" + self.schema})
        env = {k: v for k, v in os.environ.items() if not k.startswith(("YRC_", "PG"))}
        env.update(
            YRC_DATABASE_URL=scoped.render_as_string(hide_password=False),
            YRC_ENVIRONMENT="test",
            YRC_ALLOW_TEST_DATABASE="1",
            YRC_PUSH_PROVIDER="disabled",
            YRC_OCR_PROVIDER="disabled",
            YRC_ENABLE_API_DOCS="false",
            YRC_PRIVATE_STORAGE_ROOT=str(work / "probe-private"),
        )
        run_tool(
            [
                sys.executable,
                str(backend / "scripts" / "http_smoke.py"),
                "--port",
                str(port),
                "--log-path",
                str(work / "staging-api.log"),
            ],
            env,
            45,
            pulse,
        )
