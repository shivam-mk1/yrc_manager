# Backend validation stage — blocked, Flutter on hold

Latest attempt: GitHub Actions configuration with a fresh PostgreSQL 16 service is
now present. See [CI configuration, actual local retry results and evidence](ci-validation.md).
PostgreSQL binaries are now installed, but socket connection/bind is still denied.
Full dependency installation and API startup remain blocked. The historical
investigation below describes the earlier environment; no CI run has occurred.

## Actual results

| Check | Result |
| --- | --- |
| Unit tests | **31 passed** |
| Database/HTTP integration cases | **42 skipped, 0 executed** |
| Required integration gate | **Failed**, exit 4: database URL missing |
| Prerequisite preflight | **Blocked**, exit 2 |
| Python compilation and full Flake8 (100-character limit) | Passed |
| Ruff | Not run; unavailable |
| Actual Uvicorn CLI startup | **Failed**, exit 1: SQLAlchemy missing |
| Actual HTTP probe to `/health/live` | **Failed**, curl exit 7; no response |
| PostgreSQL migrations | **Not executed** |

Skipped cases are not passed cases. Collection is not execution. The exploratory
pytest command exits 0 with skips; the required gate rejects missing prerequisites
or any skipped cases.

Direct command evidence:

- [Test output](evidence/tests.txt)
- [Full integration inventory](evidence/integration-inventory.txt)
- [Required integration gate](evidence/integration-gate.txt)
- [Preflight](evidence/preflight.txt)
- [Actual startup traceback](evidence/startup.log)
- [Actual HTTP probe error](evidence/http-attempt.txt)

## Why integration tests cannot run here

The fixture skips immediately when `YRC_TEST_DATABASE_URL` is unset. All ten
original cases took this branch, before imports, migrations or database access.
The 32 added cases currently take the same branch.

No PostgreSQL binaries (`postgres`, `initdb`, `pg_ctl`, `psql`) were found in
standard installation locations, `/opt`, or user-local installations. No PostgreSQL
Unix sockets were found under `/tmp`, `/run`, or `/var/run`. There is no configured
database URL, and no PostgreSQL package in the apt cache. Docker access was
already denied. No permissions, groups, sandbox rules or privileges were changed
and no unrestricted access was requested.

The sandbox denies TCP (`AF_INET`) socket creation with `EPERM`, including
localhost. PyPI DNS lookup fails. Unix (`AF_UNIX`) socket creation succeeds, so
an installed PostgreSQL server on an authorized Unix socket would be usable in
principle, but none exists. There is no accessible test database.

The offline cache allowed compatible FastAPI, Uvicorn, HTTPX and psycopg binary
driver installation. The driver imports successfully using its binary implementation;
this does not establish a database connection. Complete installation remains blocked
by missing compatible SQLAlchemy 2.0, Alembic, pwdlib/Argon2, pydantic-settings,
Ruff and the specified setuptools build backend. Cached SQLAlchemy 2.1 was not
substituted for the selected 2.0 range. The password hasher was not replaced.

## Changes in this validation stage

- Added `/health/ready`: real `SELECT 1` and supported migration revision `0002`
  checks. Connection errors, absent migration metadata or unsupported revisions
  return generic 503. `/health/live` remains a process-only check.
- Added `pytest --require-integration` and `python -m yrc.validate`. Missing
  prerequisites or skipped tests prevent a successful required gate. The gate
  checks dependencies, pip consistency, Ruff, unit/database/HTTP tests and writes JUnit.
- Expanded integration coverage from 10 to 42 cases, using actual PostgreSQL
  engines when configured. No mocked database replaces those connections.
- Added a separate real Uvicorn/HTTPX test over a temporary Unix socket. It checks
  actual server startup, readiness, login, protected requests, forbidden administration,
  logout/revocation and shutdown. It is written but has not executed.
- Removed `public` from test-engine search paths so missing tables cannot fall back
  to existing application tables. Each case migrates an initially empty random
  schema and cleans up only that schema.
- Documented direct PostgreSQL setup without Docker, an offline wheelhouse procedure,
  and the remaining lack of a tested exact dependency lock.

No SQL schema, migration, business-rule, role-default or relationship changes were
made. Both existing migrations remain unexecuted here. Future migrations must
update the API-supported revision constant. Tests target clean **schemas** inside
an explicitly supplied disposable database; no whole-clean-database validation
has occurred.

## Prepared integration cases — none executed

The original ten cover login/logout and hashed sessions, no public signup,
one-use invitations, YRC Admin escalation prevention, deactivation, session expiry,
durable login throttle, current grants, append-only audit and mandatory slip metadata.

The 32 added cases cover:

- 15 Volunteer/Domain Lead/Coordinator denials for users, roles, invitations,
  permission configuration and audit APIs.
- 3 account-modification denials for those roles.
- 1 check of Domain Lead/Coordinator operational grants and default routine
  goodies restriction to Domain Lead.
- 4 rejected invitation cases: expired, revoked, inactive issuer, inactive domain;
  no partial member/person records may remain.
- 1 clean-schema migration and repeated upgrade-to-head check.
- 5 FK/unique/transaction/relationship checks: nonexistent person, duplicate domain
  and normalized login, transaction rollback, user/person/domain association with
  restricted deletion, and nonexistent requisition file.
- 2 readiness cases: current/stale revision and absent migration table.
- 1 actual Uvicorn HTTP startup/authentication/readiness test.

## Implementation gaps, separate from environment blockers

| Requested workflow | Current status |
| --- | --- |
| Domain Lead owns routine requests; Coordinator can operate | Default grants and pure scope policy exist; operational APIs/owner workflow are absent. End-to-end behavior is unverified. |
| Routine goodies restricted to Domain Lead | Default grants encode it. No handover API exists, so enforcement and duplicate handover are not verified. |
| Non-tagged volunteer can help active request | Participation API is absent. Not verified. |
| Secure upload and mandatory requisition slip | Upload/storage/finalization API is absent. Prepared NOT NULL/FK tests are unrun; metadata does not prove verified bytes or file type. |
| Slip/OCR/request correspondence | Ownership, wrong asset types and OCR/file correspondence remain documented schema/API gaps. |

Grant tests cannot establish missing endpoint behavior. No mock endpoints,
fake uploads, database substitutes or invented startup/HTTP success logs were used.

## Completion requirements

Provide an approved compatible offline wheelhouse plus PostgreSQL through allowed
connectivity, or run the documented validation in a suitable development/CI
environment. An authorized local Unix socket is supported; Docker privileges are
unnecessary. From `backend/` after full dependency installation:

```bash
export YRC_TEST_DATABASE_URL='postgresql+psycopg://test_user@/yrc_test?host=/run/postgresql'
export YRC_ALLOW_TEST_DATABASE=1
python -m yrc.validate
```

Use a dedicated disposable test database. Foundation completion requires zero
skips and actual startup, HTTP and migration evidence. Then implement and validate
the missing operational workflows before Flutter development.
