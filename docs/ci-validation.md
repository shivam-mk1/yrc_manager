# PostgreSQL 16 CI validation

The GitHub Actions workflow is `.github/workflows/backend-tests.yml`. It uses an
Ubuntu runner, Python 3.12 and an ephemeral `postgres:16` service with no persistent
volume. Credentials in the workflow belong only to that disposable service. No
production database, real donor/patient records or sandbox Docker socket is used.

The service configuration follows the
[GitHub PostgreSQL service-container documentation](https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers).
Action usage follows the official
[setup-python](https://github.com/actions/setup-python) and
[artifact upload](https://github.com/actions/upload-artifact) documentation.

## What the workflow runs

1. Checkout with read-only repository permission and no persisted credentials.
2. Create a repository `.venv`; install the existing setuptools range, wheel and
   `./backend[test]`. No global installation and no manifest version changes.
3. Run `pip check`, record resolved versions and verify declared prerequisites.
4. `scripts/check_fresh_database.py` requires explicit test configuration,
   PostgreSQL major version 16 and no user tables, then executes actual
   `alembic upgrade head` against the new database. It verifies revision `0002`.
   It never drops existing tables to force a clean result.
5. `scripts/http_smoke.py` starts a separate Uvicorn process against that migrated
   database and sends actual HTTP requests: `/health/live` -> 200,
   `/health/ready` -> 200 and unauthenticated `/api/v1/auth/me` -> 401. The process
   is stopped afterwards. Those are expected results, not observed CI results yet.
6. Execute all 31 unit tests and all 42 integration cases with
   `--require-integration`, preserving JUnit and console output. Each integration
   case separately migrates a new schema. The existing HTTP integration case also
   starts real Uvicorn over a Unix socket and exercises authentication with
   synthetic users. No database or HTTP transport mock replaces those checks.
7. Ruff and Python compilation include the new scripts. Artifacts preserve actual
   migration, startup, HTTP, test and resolved-dependency output, including on failure.

Both command pipelines and the no-skip pytest gate propagate failures. A workflow
file alone is not proof that these steps passed.

## Triggering and inspecting a run

The workflow runs on pushes/pull requests touching `backend/` or the workflow,
and supports manual **Actions -> Backend validation -> Run workflow** after the
file exists in a GitHub repository. Download its `backend-validation-*` artifact
and inspect the JUnit counts, tests log, migration log and API startup/HTTP logs.

This workspace currently has an unborn local branch, no GitHub remote, no GitHub
CLI/credentials and no GitHub connector capable of dispatching Actions. Therefore
no workflow was pushed or dispatched and no GitHub run URL is available. Publication
and an actual Actions run are outstanding; workflow syntax checks do not execute it.

## Local retry results

The existing repository `.venv` was reused. No Python lockfile was present; the
existing `backend/pyproject.toml` remains the dependency authority. There is no
validated exact lock, and CI records its resolved versions as evidence rather
than inventing one before installation succeeds.

Despite outbound access being enabled outside this process, the current sandbox
still denies TCP socket creation and cannot resolve PyPI/GitHub. Installing all
declared dependencies was attempted again and failed downloading setuptools.
SQLAlchemy 2.0, Alembic, pwdlib/Argon2, pydantic-settings and Ruff remain unavailable.
No incompatible cached versions or alternative password implementation were used.

PostgreSQL 16.15 binaries and `/run/postgresql/.s.PGSQL.5433` are now present.
Connecting to that socket was denied by the sandbox. An independently initialized
private cluster under `/tmp` successfully ran `initdb`; starting it failed with
`could not bind Unix address ... Operation not permitted`. Initialization is not
migration validation. No application or production records were read or changed.

| Local check | Actual result |
| --- | --- |
| Unit tests | **31 passed** |
| Required integration execution | **Blocked before collection**, missing configured test URL/dependencies; zero integration cases executed |
| Full installation | **Failed**, DNS/network restriction |
| PostgreSQL private cluster initialization | Succeeded; server socket bind **denied** |
| Alembic on fresh database | **Not executed** |
| Actual Uvicorn startup retry | **Failed**, missing SQLAlchemy |
| Live HTTP/readiness | **Not executed successfully** |
| Workflow YAML/required structure | Parsed and checked locally; not executed by Actions |
| Python compilation and Flake8 | Passed |

Evidence: [installation](evidence/ci-stage-install.log),
[unit results](evidence/ci-stage-unit-tests.txt),
[integration gate](evidence/ci-stage-integration-gate.txt),
[preflight](evidence/ci-stage-preflight.txt),
[PostgreSQL startup](evidence/ci-stage-postgres.log),
[API startup](evidence/ci-stage-startup.log).

Flutter stays on hold. The existing unimplemented operational workflows documented
in `validation.md` also remain outstanding; a future green foundation job will
not establish that file uploads, request participation or goodies APIs exist.
