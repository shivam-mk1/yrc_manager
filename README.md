# YRC KIIT — Blood Donation Management

The repository continues the existing FastAPI/PostgreSQL backend;Flutter remains on
hold. The accepted remote baseline is commit
`97437f641529cb8e2d361aaadc57674c086823ea`,[CI46365600188](https://github.com/shivam-mk1/yrc_manager/actions/runs/46365600188):
119 unit+240 PostgreSQL integration=359 passed,zero skips,migration0006,actual HTTP,
Ruff and compilation passed (user-verified remote evidence). The original345-test
Phase3C run remains historical evidence;review found two defects corrected in0006.

Subsequent Phase3D–3H increments passed sequential local gates. Phase3I implementation
and final expanded acceptance evidence are recorded in [validation](docs/phase3i-validation.md).
Final local gate:174 unit+395 PostgreSQL integration=569 passed,zero failures/skips;
fresh/upgrade0013,HTTP,Ruff,compilation and whitespace passed.
Current migration/readiness head is0013. No new commit,push or remote CI result is
claimed for this working tree. Live external-provider and production recovery acceptance
remain separate deployment requirements.

Read [architecture](docs/architecture.md),[API contracts](docs/api.md),
[checklist](docs/checklist.md),[CI evidence](docs/ci-validation.md) and the
[backend inventory](docs/backend-inventory.md). Original supplied references under app/
and migrations0001–0006 are preserved. No public registration or automatic permission
inheritance exists;authorization is enforced in services and SQL safeguards.

## Implemented backend

- Invitation-only accounts,expiring/revocable sessions,explicit role/domain grants,audit.
- Private verified mandatory requisition slips,durable OCR/manual correction,blood requests.
- Manager tagging,independent Volunteer participation,scoped activity and in-app inbox.
- Donor privacy/history,separate matches,immutable SELF/ARRANGED donations,calendar-month
  tracking estimates (never medical clearance),private optional photographs and goodies.
- Durable push outbox,fenced leases,retries/device management and optional FCM adapter.
- Volunteer domain membership lifecycle,self availability and own consolidated assignments.
- Events/camps,capacity-safe registrations,volunteer shifts,tasks and operational reports.
- Meeting audiences/snapshots,manager attendance,reasoned corrections and absence decisions.
- Targeted notices,durable publishing,acknowledgements and private validated attachments.
- Scoped analytics,safe bounded CSV,audit queries,encrypted backup jobs,distinct-SA restore
  approval,pre-backup and isolated staging validation. Private file inventory retains
  uncertain objects;no unsafe automatic orphan deletion or production cutover endpoint.

Goodies routine provision defaults to Domain Lead only;Coordinator monitors,YRC Admin
and Super Admin use separately permissioned reasoned overrides. New role grants are
explicit in forward migrations and documented in the inventory. No Flutter files exist.

## Setup

Python3.12+,PostgreSQL16 and permitted package downloads are required. PostgreSQL16 client
utilities pg_dump/pg_restore are needed for recovery tests/workers. Docker is optional;
never change an existing server/occupied port just to run validation.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e './backend[test,backup]'
python -m pip check
cp .env.example .env
```

Edit private ignored .env with your own database credentials and configuration. Keep
unrelated settings;never commit secrets. Use postgresql+psycopg URLs with URI-safe
credentials. With an authorized development PostgreSQL database available:

```bash
cd backend
alembic upgrade head
python -m yrc.cli bootstrap --email admin@example.org --name 'Initial Admin' --phone '+919999999999'
uvicorn yrc.main:create_app --factory --host 127.0.0.1 --port 8000
```

Bootstrap privately prompts for a password and refuses populated users. Provision later
accounts through authorized invitations;email delivery is not implemented. Optional
seed-development works only in an empty development database and prints synthetic
credentials once;never use in production. Compose remains an optional development
configuration with original127.0.0.1:5432 mapping;local validation used an independently
provisioned PostgreSQL16.15 service at5433 without starting Docker or altering yrc_test.

YRC_ENABLE_API_DOCS=true exposes /api/docs and /api/openapi.json in development;disable
in production. /health/live checks the process;/health/ready requires reachable database
at0013. Core dependencies and test/backup extra are declared in backend/pyproject.toml;
resolved local/CI versions are retained only in ignored validation artifacts. Dependency
ranges are not an exact production lock;review/pin a release environment separately.

## Complete validation

Use dedicated synthetic databases and YRC_ENVIRONMENT=test,YRC_ALLOW_TEST_DATABASE=1.
YRC_DATABASE_URL is the dedicated validation DB;YRC_TEST_DATABASE_URL is the separate
integration DB. YRC_TEST_STAGING_DATABASE_URL must be a different disposable DB from
the integration source;when omitted locally,the dedicated validation DB is used only
for new random staging schemas. Never point these settings at production. The test
account must create temporary schemas and access pgcrypto. No SQLite or integration
mocks substitute for PostgreSQL.

```bash
cd backend
python -m yrc.validate --preflight-only
python -m yrc.validate
python scripts/check_fresh_database.py --isolated-schema
python scripts/http_smoke.py
python -m compileall -q yrc tests migrations scripts
```

The official gate runs pip check,Ruff and all unit/integration tests with
--require-integration and JUnit;missing configuration or ANY skipped test fails.
Preflight checks prerequisites,not database connectivity. Separate migration/HTTP/
compilation commands remain required. Tests include actual PostgreSQL upgrades,
concurrency,authorization,rollback,OpenAPI and encrypted pg_dump/staged pg_restore
with real Uvicorn live200/ready200/unauth auth-me401. The fresh local migration uses a
new isolated schema and preserves existing tables. CI's default migration command
instead refuses any user tables and migrates a completely fresh temporary PostgreSQL16
service;it provisions a second temporary database for isolated restore tests.

Run git diff --check from repository root. Keep raw logs,JUnit XML,ci-artifacts,
.env,.venv,private storage,caches and dumps ignored. Warnings remain visible,not
suppressed. See each phase3d–phase3i validation document for actual counts and failures.

## Workers and deployment

Run each command independently from backend/ under its reviewed private environment:

```bash
python -m yrc.modules.ocr.worker --help
python -m yrc.modules.notifications.worker --once
python -m yrc.modules.backups.worker --health
python -m yrc.modules.files.reconcile --grace-hours 24 --limit 1000
```

Check the OCR worker entry point in API documentation before deployment;it requires
configured Tesseract/Poppler when enabled. Default OCR disabled permits manual entry.
Notification worker handles durable notice publishing and optional push. Disabled FCM
retains delivery work and never reports live push success. Install optional backend[push]
for FCM or backend[s3] for S3;use secret-manager/IAM credentials,never tracked files.

[Backup/recovery runbook](docs/backup-recovery-runbook.md) and deploy/ examples describe
least-privilege metadata/source/staging identities,private offsite encrypted storage,
key escrow,retention,staging and operator cutover. Production backup requires separate
private external storage;local encrypted test artifacts are not offsite backup proof.
Live FCM,S3,Tesseract,production identity separation and controlled cutover remain
unverified until configured and tested on the deployment. Staging success is never a
claim that production was restored. File inventory never automatically deletes objects
whose transactions may still commit.
