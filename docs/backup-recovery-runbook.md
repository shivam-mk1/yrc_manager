# Backup,staging recovery and private-object operations

These procedures support Phase3I. No production cutover or live external storage
acceptance is implied. Do not run restore tools against the source database. API requests
never accept commands,URLs,paths,keys or target database names.

## Prerequisites and isolation

Install Python3.12+ and PostgreSQL16 `pg_dump`/`pg_restore`. In the project virtualenv:
`python -m pip install -e './backend[test,backup]'` then `python -m pip check`.
The backup extra supplies authenticated encryption;core API imports do not require it.
API,notification worker and backup worker are separate processes and service identities.
The backup process needs the backup extra;its configuration is private and must NOT be
copied into the API or notification worker environment.

Provision three distinct credentials through authorized operator tooling:

1. Metadata executor:limited job-state/history/audit writes and read-only authority
   queries. Cannot INSERT restore requests or change approvals,initiator,source or reason.
2. Source reader:SELECT on source schema tables/sequences,USAGE on schema,CONNECT only;
   no table writes,role administration or ownership. Update grants after new migrations.
3. Staging executor:ownership only of a distinct empty isolated staging database. No
   production connection/write rights. Network policy must enforce this separation.

`deploy/backup-worker-grants.sql` is an operator template,not executed automatically.
Use private role provisioning,never chat,API requests or checked-in credentials. Review
native grants and trigger/function privileges under your managed PostgreSQL policy.
The application database role must not own/disable audit/integrity triggers in production.
Local CI uses synthetic owner credentials and does not validate production role ACLs.

Set the worker's private environment (all names prefixed YRC_):

- DATABASE_URL:metadata worker login,not the API account or source-reader login.
- BACKUP_ENABLED=true;BACKUP_SOURCE_DATABASE_URL:separate read-only source.
- BACKUP_ENCRYPTION_KEY:a fresh CSPRNG32-byte base64 key,loaded from secret manager.
- BACKUP_ENCRYPTION_KEY_ID:nonsecret rotation identifier;retain prior keys separately.
- BACKUP_SCHEMA:fixed source/staging schema,default public.
- BACKUP_STORAGE_BACKEND=s3 in production;BACKUP_S3_BUCKET,ENDPOINT,REGION:separate private
  offsite backup location and separately scoped S3 credentials through the normal SDK
  credential provider. Production rejects the application bucket and local adapters.
- BACKUP_WORK_ROOT:owned0700 tmpfs or encrypted temporary workspace,for example
  /run/yrc-backup. Plaintext temporary archives0600 are removed after each operation.
- RESTORE_STAGING_DATABASE_URL:fixed distinct isolated database,otherwise restore
  execution stays disabled. Its database name must differ from source and metadata.
- BACKUP_LEASE_SECONDS,MAX_ATTEMPTS,TIMEOUT_SECONDS,MAX_BYTES:bounded resource policy.
- BACKUP_SCHEDULE_HOURS and BACKUP_RETENTION_DAYS:optional operator-approved policy.
  No organizational/legal retention period is invented by the application.

Use TLS verify-full for remote PostgreSQL source connections. Production source checks
reject writable credentials. Configure independent least-privilege object-store
credentials and external bucket public-access blocking;encrypted local files on the
source host are development evidence,not secure offsite backups. Keep encryption key
escrow separate from backup objects. Key-ID mismatch blocks restore;switch to the
reviewed retained profile/key for old backups rather than silently trying arbitrary keys.
External storage separation,durability,key recovery,ACLs and delivery must be accepted
on the actual deployment before claiming production backup readiness.

## Execute and monitor

From backend/,run `python -m yrc.modules.backups.worker --health`,or `--once` for one
bounded poll. Normal mode polls durably and honors shutdown signals between operations.
Leased operations finish or time out;systemd KillMode=control-group bounds descendants
on forced shutdown. `deploy/yrc-backups.service` is an example,not an installed service.
Disabled execution reports DISABLED and leaves queued work intact. API health is
`GET /api/v1/backups/worker-health` under backup.view;stale heartbeats are labelled.

Super Admin with backup.manage queues POST /backups with a UUID idempotency key.
YRC Admin/Super Admin with backup.view can inspect safe metadata and immutable history.
pg_dump uses an exported repeatable-read snapshot;revision and dump refer to that
snapshot. Controlled argument lists never use a shell;credentials use0600 PGPASSFILE,
not process arguments or diagnostic logs. Time,size,attempt and lease limits apply.

AES256-GCM authenticates a random-nonce format header,ciphertext and tag. Upload is
private;downloaded ciphertext must match size/SHA256 and authenticate/decrypt before
SUCCEEDED is committed. Metadata and history are immutable afterwards. Unknown commits
retain objects;negative queries never authorize cleanup. Error output uses safe codes;
no raw tool diagnostics,URLs or personal data are returned.

Retryable backup failures use durable exponential delays and bounded attempts. Expired
leases are fenced and recovered;exhaustion is FAILED. Do not manually edit terminal
records or fabricate successful metadata. Investigate the safe code and submit a new
request after correcting operator configuration.

## Restore request,approval and staging

1. Initiating Super Admin POST /restores referencing a verified encrypted backup and
   meaningful reason,with idempotency key. Unverified legacy backups are not accepted.
2. A DIFFERENT active Super Admin with backup.manage approves/rejects using current
   version and reason. Approval and source identity cannot be rewritten.
3. Worker rechecks both authorities. It queues a linked PRE_RESTORE backup and waits
   for encrypted,verified success before any restore begins.
4. A fixed-target advisory lock serializes staging operations. Ciphertext checksum,
   size,key ID,storage namespace,source revision and GCM authentication are verified.
5. pg_restore runs with a single transaction into the fixed distinct empty staging
   database. It never uses --clean,drops tables,or overwrites existing objects. Known
   revisions upgrade forward through Alembic. Actual Uvicorn probes must return live200,
   ready200 and unauthenticated auth/me401. Only then is status STAGED recorded,with
   exact revision and HTTP evidence. STAGED does NOT mean production restored/cutover.
6. Expired/ambiguous staging execution becomes BLOCKED,never automatic destructive
   retry. Inspect isolated staging under authorized operator control. Preserve evidence
   and request a new exercise only after separately approving an empty target.

Keep all workers disabled inside staging and isolate its outbound network. A restored
outbox may contain pending work;do not start delivery or schedule workers from a backup
without reviewing already-delivered notifications,idempotency and external effects.
The application HTTP probe starts no background workers or external delivery.

Production cutover remains an explicit operator operation:maintenance/write fence,
verified latest pre-cutover backup,distinct approval,staging data/application validation,
reviewed connection change,health verification and rollback plan. No API performs a
production destructive restore. Never use ordinary CI for production recovery. Test
key escrow,offsite retrieval,RTO/RPO and controlled cutover with deployment operators.

## Retention

Configured retention retires only confirmed verified backups older than policy and not
referenced by an active restore. RETIRING commits BEFORE object deletion,so new restore
requests reject it. Failed/uncertain retirement preserves state/object for inspection;
retries are idempotent. RETIRED retains all metadata/audit/history. No automatic deletion
of uncertain photo/notice/requisition or failed-upload backup orphans is performed.

## Private application-file inventory

`python -m yrc.modules.files.reconcile --grace-hours 24 --limit 1000` is dry-run only.
It inventories local private storage with safe object IDs,age,reference outcome and
RETAIN action;it never follows symlinks or exposes contents/storage paths. Limits are
bounded. A missing DB reference,even after a grace interval,is not proof that an older
transaction cannot still commit. There is deliberately no delete switch.

For S3,use provider private inventory under operator credentials. Keep it private and
apply the same retention principle;the utility does not enumerate or delete S3 objects.
For any proposed manual deletion:freeze ALL writers/workers,verify no outstanding or
prepared transactions can commit,resolve ambiguous writes,compare verified DB/file
inventories under the fence,and obtain explicit operator approval for exact object IDs.
Take a recoverable inventory/backup and preserve an audit of operator actions. If the
write fence and absence of in-flight/prepared writes cannot be proven,retain objects.
Do not implement cron deletion from a single negative query or object age alone.
