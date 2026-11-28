# YRC KIIT — Blood Donation Management

This repository contains the supplied references, the CI-validated backend
foundation and verified Phase 3A blood-request backend. Phase 3B coordination and
in-app notifications are implemented with validation pending. Later modules and Flutter remain on hold.

Read [architecture and schema review](docs/architecture.md), the
[development checklist](docs/checklist.md) and [API documentation](docs/api.md).
The [PostgreSQL 16 GitHub Actions validation](docs/ci-validation.md) describes the
workflow and verified Phase 3A run 46135594486 (126 passed, zero skipped). Phase 3B needs a new run.
The supplied files under `app/` remain unchanged. The copied baseline migration
is byte-identical to `app/yrc_kiit_schema.sql`.

## Implemented in this increment

- Versioned PostgreSQL reference schema and authentication/domain hardening migration.
- FastAPI modules for authentication, permission enforcement, user administration and audit.
- Invitation-only member provisioning; expiring, hashed, single-use invitation tokens.
- Argon2 password hashing, expiring/revocable opaque sessions and durable login throttling.
- Explicit database permission grants; administrative role-escalation protections.
- Domain membership foundation, administrative account deactivation and audit records.
- Bootstrap/development seed commands, tests and local PostgreSQL Compose configuration.
- Private requisition uploads, durable OCR processing, reviewed request creation,
  scoped document access, minimized request listings and request history (Phase 3A).
- Versioned volunteer coordination, independent participation, safe activity history
  and transactional in-app notifications (Phase 3B, validation pending).

No public registration endpoint exists. Higher hierarchy does not automatically
inherit grants. Coordinator has Domain Lead request-operation grants and goodies
monitoring; routine goodies provision defaults to Domain Lead only.

## Setup

Prerequisites: Python 3.12+, PostgreSQL 16+ (or Docker Compose with socket access).
Dependency downloads require package-index access. Flutter is the selected client
technology; there is no Flutter source/build command in this increment.

From the repository root:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e './backend[test]'
cp .env.example .env
```

Edit `.env`: set a strong `POSTGRES_PASSWORD` and a matching
`YRC_DATABASE_URL` using the `postgresql+psycopg://` scheme. URL-encode special
characters in connection credentials. Never commit `.env`.

```bash
docker compose up -d postgres
cd backend
alembic upgrade head
python -m yrc.cli bootstrap --email admin@example.org --name 'Initial Admin' --phone '+919999999999'
uvicorn yrc.main:create_app --factory --host 127.0.0.1 --port 8000
```

Bootstrap prompts privately for a password and only works while `users` is empty.
Afterwards, provision members through authenticated invitations. The API returns
the invitation token once to the authorized issuer; share it privately. Email
delivery is not implemented and no email is sent automatically.

For an **empty development database**, use `python -m yrc.cli seed-development`
instead of bootstrap. It creates synthetic accounts for all five roles and prints
random credentials once. It refuses to run outside `development`, and cannot run
over existing users. Do not seed production.

Set `YRC_ENABLE_API_DOCS=true` locally to expose `/api/docs` and
`/api/openapi.json`. Keep it false for production. Liveness is `/health/live`;
this checks the process, not database connectivity.

Database readiness is `/health/ready`; it requires a reachable PostgreSQL database
at migration revision `0004`, otherwise returns 503. Revision 0003 passed Phase 3A
CI; revision 0004 requires its own validation run.

## Tests

From `backend/` with the virtual environment active:

```bash
pytest tests/unit -q
ruff check yrc tests migrations
python -m compileall -q yrc migrations
```

Integration tests require the complete dependencies and a **disposable PostgreSQL
database**, with permission to create schemas/extensions. Use a test-only account.
Each test creates and removes a randomly named schema; no existing application
tables are reused. Do not point these tests at production.

```bash
export YRC_TEST_DATABASE_URL='postgresql+psycopg://test_user:test_password@127.0.0.1:5432/yrc_test'
export YRC_ALLOW_TEST_DATABASE=1
pytest tests/integration -q
```

The required validation gate refuses missing prerequisites or skipped tests:

```bash
python -m yrc.validate --preflight-only
python -m yrc.validate
# Or run the no-skip database suite directly:
pytest tests/integration --require-integration -ra
```

The gate runs dependency consistency, Ruff, unit tests, PostgreSQL integration
tests and an actual Uvicorn HTTP test over a temporary Unix socket. Integration
tests use real PostgreSQL connections; TestClient-based cases are distinct from
the separate real HTTP test. Phase 3A passed 45 unit and 81 integration tests in CI.
Phase 3B expands the suite; its required database/HTTP checks remain pending.

Docker is optional. An already-installed PostgreSQL server can be used with a
disposable database and `YRC_TEST_DATABASE_URL`. For an allowed local Unix socket:

```bash
export YRC_TEST_DATABASE_URL='postgresql+psycopg://test_user@/yrc_test?host=/run/postgresql'
```

Use a dedicated test database/account with schema-creation permission and pgcrypto
already installed (or authority to install that extension). No Docker privileges
are needed. The current sandbox still restricts database connectivity and dependency
installation; the existing GitHub Actions PostgreSQL 16 service is the validation path.

For offline installation, prepare compatible wheels on a machine with permitted
package access using the same Python version/platform:

```bash
python -m pip wheel --wheel-dir wheelhouse './backend[test]' 'setuptools>=75,<81' wheel
```

Transfer that wheelhouse without secrets; in the restricted workspace install:

```bash
python -m pip install --no-index --find-links wheelhouse 'setuptools>=75,<81' wheel
python -m pip install --no-index --find-links wheelhouse --no-build-isolation -e './backend[test]'
python -m pip check
```

These are setup procedures, not evidence that a complete offline bundle exists.
A tested, exact dependency lock remains pending successful full resolution; broad
version ranges in `pyproject.toml` are not an exact lock. Do not substitute cached
SQLAlchemy 2.1 for the selected 2.0 range or replace the password hasher to make tests run.

Without `YRC_TEST_DATABASE_URL`, integration tests skip explicitly. Skips are not
proof of working migrations or API flows. See [validation evidence](docs/validation.md).

## Deployment and recovery status

The production topology is Flutter clients → TLS reverse proxy → FastAPI → private
PostgreSQL, with separate storage/OCR/push workers. Provider integration, containers,
Flutter builds and deployment automation are pending. This is not a deployable
complete management system yet.

Before exposing the authentication API: configure TLS, an explicit CORS origin list,
edge per-IP request limits/body limits, database TLS and separate least-privilege
migrator/runtime identities. In particular, an API runtime identity must not own tables,
alter triggers or update/delete audit logs. Set environment to `production`, disable
development seeds/docs, pin a tested dependency lock and arrange secret management.
The account throttle supplements edge limits; it does not replace them.

Migrations intentionally refuse destructive downgrade. Changes must be forward
migrations or recovery from a verified backup. PostgreSQL backup/restore commands
and a recovery drill must be validated in the target deployment before release.
The reference backup/restore tables are present, but no backup execution endpoint,
scheduler, encrypted artifact pipeline or restore workflow has been implemented.
Never present those tables alone as working backup/recovery functionality.

## Next increment

Validate Phase 3B migration 0004 and the expanded suite before the next increment.
See [Phase 3B design](docs/phase3b-design.md) and [validation](docs/phase3b-validation.md).
The API uses PostgreSQL alone for in-app notifications; no external push service is
configured. [Phase 3A operations](docs/phase3a-operations.md) still covers storage/OCR.
Donor matches, donations, goodies, external push and Flutter remain on hold.
