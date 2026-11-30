# Phase3I — analytics,audit,backup/recovery and private inventory

Prerequisite Phase3H local gate:526 passed,zero skips,head0012. Migration0013 extends
existing backup_runs/restore_logs/audit_logs,never recreates tables or rewrites earlier
migrations. Existing PostgreSQL16.15 pg_dump/pg_restore binaries are available.

## Reports/audit and permissions

Reuse reports.view for date/domain-scoped aggregate SQL and bounded CSV exports.
Domain Lead requires managed domain;global aggregation requires permitted global scope.
Explicit aware date bounds,maximum range/row limits,indexes and stable non-PII columns.
Requests,coordination,donors/donations/blood groups,goodies,volunteers,events/registration/
allocation/tasks,meetings/attendance and notices/acknowledgements are included. Current
membership counts are labelled current,not invented historical membership estimates.
No patient names,donor contact data,documents,meeting URLs or unrestricted person exports.
CSV uses shared formula-safe cells;exports are audited transactionally.

Audit retains existing /audit,before_id cursor and explicit audit.view. Add actor/action/
entity/type/date filters and typed responses. New nullable domain_id records known scope
for new audit writes;unknown legacy scope remains global-admin-only. No historical
backfill is fabricated. JSON responses project safe allowlisted IDs/states/counts/field
names/permission keys;raw legacy/free-text reason/private metadata never leaves generic
audit API. Stored append-only audit remains unchanged. Existing historical migration
regressions calling current services remain supported when the new column is absent.

Existing backup.view defaults YRC Admin/Super Admin;backup.manage remains reserved to
Super Admin. Every backup/restore mutation additionally verifies actual Super Admin
role,not hierarchy inheritance. Restore approval must be a distinct active Super Admin.
No new public registration/authentication or permission inheritance is introduced.

## Durable backup jobs and encryption

Extend backup_runs with idempotency,lease/token/expiry,attempt/max/due,safe errors,
source revision/schema,storage backend,encryption algorithm/key ID,verified time and
legacy marker. Old records retain unknown encryption/attribution and cannot be treated
as verified restorable backups. Manual requests queue durable jobs;worker disabled or
not configured never reports success. A separate standalone backup worker uses SKIP
LOCKED,fenced completion,heartbeats,bounded retries/dead failure and crash recovery.
Schedules are durable and coalesce missed periods without inventing historical runs.

Use optional cryptography extra for streaming AES-256-GCM (CSPRNG nonce,authenticated
format header,full tag verification BEFORE pg_restore) and SHA256/size checks. Plaintext
exists only in owned0700 private temporary workspace,files0600;production runbook uses
/run tmpfs/encrypted workspace. No decrypted bytes are acted on before tag verification.
Reference:https://cryptography.io/en/stable/hazmat/primitives/symmetric-encryption/ .
This audited primitive is necessary for authenticated encryption;no custom cipher.

pg_dump uses fixed server-configured source URL/schema,separate read-only credentials,
repeatable-read exported snapshot for revision/dump consistency,and controlled subprocess
arguments (never shell=True). Credentials use private PGPASSFILE,not command arguments
or logs. Bounded timeouts and lease heartbeats stop stale subprocesses. Ciphertext is
stored privately with random keys,downloaded/verified before SUCCEEDED,with immutable
backup activity/audit. Uncertain commits retain private objects;no compensating delete.

Storage abstraction uses streaming local test/development storage and configurable
private S3-compatible backup bucket,sharing existing key/privacy checks. Production
requires separate credentials and offsite/private encrypted storage;local files are
not claimed secure offsite backups. Credentials/key files are not API inputs/responses.
Optional retention config retires only confirmed completed backups without active
restore references;history remains. Retiring state commits before any object deletion;
restore creation rejects retired sources. Uncertain retirement retains the object.
No organization/legal retention period is invented;operator configures policy.

## Restore workflow and isolated execution

Existing restore_logs gains version,approval reason/time,pre-backup reference,lease,
source/validated revision,staging verification time,safe error and legacy marker.
REQUESTED->APPROVED/REJECTED by distinct SA;APPROVED->PRE_BACKUP with a linked encrypted
PRE_RESTORE backup job. Only verified successful pre-backup permits RUNNING. Recheck
initiator/approver active role/grants before execution. SQL guards enforce distinct
approval,verified source/pre-backup relationships and historical identity.

Worker serializes the fixed staging target with a database session advisory lock,
verifies encrypted source,restores into a distinct server-configured isolated staging
DB/schema with no conflicting objects,upgrades known revision forward if necessary,
and runs actual application readiness/HTTP probes. No API accepts URLs,paths,commands,
target names or storage keys. Production requires an empty isolated staging DB. CI
uses random synthetic schema in a separate dedicated test staging DB;never source/
production data or destructive restore. Expired/uncertain restore execution becomes
BLOCKED for inspection,never automatic destructive retry/cleanup.

STAGED means actual isolated pg_restore/revision/HTTP validation only. Production
cutover is deliberately operator-controlled and deployment-dependent;there is no API
that overwrites the source/production DB. Existing legacy SUCCEEDED rows are preserved,
not upgraded into newly verified success. Restore history/audit are immutable. Staging
workers/push/OCR stay disabled;operator runbook covers queued outbox reconciliation,
pre-cutover backup,distinct approval,maintenance and recovery. No fake live restore.

## Private file reconciliation

Implement operator inventory/dry-run only by default. Validate private roots/keys,
bound inventory,consider grace period and database references,display safe object IDs
and outcomes only. A negative query NEVER proves an unknown transaction cannot commit.
If no write-fence/quiescence proof exists,retain candidates and document manual offline
reconciliation;no automatic uncertain-orphan deletion. This differs from confirmed
retired backup deletion after durable state prevents new restore references.

## APIs/workers/test gate

/api/v1/reports/overview,volunteer-contributions,export;extended /audit;
/backups manual request/list/detail/history/worker-health;
/restores request/list/detail/decision/history. Explicit Pydantic contracts,pagination,
versions,idempotency and minimum safe metadata. Worker command independent of Uvicorn;
example least-privilege service and operator runbooks. No external provider credentials.

Unit crypto/tamper/key errors/config redaction/CSV/report contracts;real PostgreSQL
scopes/aggregates/export limits/audit filters/rollback,backup claims/retry/encryption/
storage integrity/retention,restore distinct approval/pre-backup/SQL guards,actual
pg_dump+pg_restore into dedicated separate staging schema with real HTTP,crash fencing,
legacy0012 preservation and orphan retention under uncertain transaction. CI adds a
second database in the same temporary PostgreSQL16 service,not a new infrastructure
service. Tests fail rather than skip missing integration/staging prerequisites.
Full suite,fresh/upgrade0013,HTTP,Ruff/compile/whitespace plus manual authorization/
migration/secret review before final handoff. Production S3/FCM/Tesseract and cutover
remain separately configured deployment acceptance,not implied by adapters/tests.


Least-privilege deployment separates API approval writes from executor runtime writes.
Worker cannot INSERT restore requests or UPDATE approval/source/initiator/reason columns;
only API authority does. Authority helpers perform fresh read-only Principal checks,
without row-lock privileges on user/permission tables;runtime SQL guards re-evaluate
approval authority before consequential transitions. This avoids granting the worker
account administration just to acquire row locks. Staging and source credentials are
server-fixed and distinct from metadata credentials in production. CI uses isolated
synthetic credentials only and does not claim production ACL/offsite acceptance.
