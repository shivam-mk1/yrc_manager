# Phase 3A configuration and recovery

Install declared dependencies in the project virtual environment, then from `backend/`:

```bash
alembic upgrade head
uvicorn yrc.main:create_app --factory --host 127.0.0.1 --port 8000
```

Head is 0003. The migration does not rewrite 0001/0002. It rejects duplicate existing
request/slip relationships rather than silently merging/deleting them. Old assets
remain unverified. Audit and reconcile legacy duplicate references, object existence,
checksum, ownership/type and storage location before migrating a populated system.
Use backups and a staging migration first; never set verified_at solely to bypass checks.

## Private local storage

Set `YRC_STORAGE_BACKEND=local` and `YRC_PRIVATE_STORAGE_ROOT` to an owned private
0700 directory outside all static/web serving paths. Objects are 0600 and keys are
random 64-character hex strings, independent of filenames. Local writes use a
private temporary file, fsync and atomic no-overwrite publication. Symlink object
reads are rejected. Do not mount this directory into a public frontend server.
Use a persistent private volume outside development; `/tmp` is only a development
default. The storage process identity and worker must share authorized access.

The API streams and caps the raw request body before parsing (default 10 MiB).
Configure matching reverse-proxy body/timeout/rate/concurrency limits. Parsing
limits are defense-in-depth, not a complete malware scanner. If scanning is added,
assets must stay unverified until it succeeds. Downloads are authorized attachments,
never raw public filesystem paths.

Objects are stored before asset/job creation commits. Rollback deletes the generated
object when a database recheck confirms no committed reference exists. If the DB is
unavailable or commit outcome ambiguous, retain the private object. Operator recovery:
stop uploads/worker; back up database and object storage; compare each generated
object key with file_assets.storage_key, verify referenced objects against stored
size/checksum, and quarantine orphan objects after reconciliation. Do not delete
objects while uploads may be in flight. Stale `.upload-*` files can be quarantined
after all writers stop. No arbitrary retention period is assumed by the application.

## Optional S3-compatible storage

Install `python -m pip install -e '../backend[s3]'` from backend/ (or
`python -m pip install -e './backend[s3]'` from the repository root). Configure
`YRC_STORAGE_BACKEND=s3`, `YRC_S3_BUCKET`, optional `YRC_S3_ENDPOINT` and
`YRC_S3_REGION`. Credentials use the standard AWS SDK environment/IAM chain;
never place credentials in code or return them to clients. Production custom
endpoints require HTTPS. The adapter requires bucket-level public-access blocking
and AES256 server-side encryption; unsupported/missing privacy configuration fails
closed. Give only the required private-bucket operations to the service identity.

S3 is configurable and implemented, but no live bucket integration is validated by
the local-storage tests. Changing backends requires migrating/reconciling old
objects and metadata; mismatched backend references fail closed. No presigned public
URLs are generated; backend authorization proxies all reads.

## Durable OCR

Default `YRC_OCR_PROVIDER=disabled` is explicit: a worker records FAILED with
NOT_CONFIGURED, never invented extraction data. Manual complete submission still works.
For actual OCR install Tesseract 5, its English language data and Poppler (`pdftoppm`):

```bash
# Debian/Ubuntu deployment image provisioning, outside a restricted Codex sandbox:
apt-get install tesseract-ocr tesseract-ocr-eng poppler-utils
```

Set `YRC_OCR_PROVIDER=tesseract`, then run a separate supervised worker from backend/:

```bash
python -m yrc.modules.ocr.worker
# Process at most one available job, useful for an operator/test environment:
python -m yrc.modules.ocr.worker --once
```

A successful upload atomically queues an ocr_extractions row. Workers claim jobs
with FOR UPDATE SKIP LOCKED, commit the claim, process outside the transaction and
fence completion with a lease token. Crash leases expire after ten minutes; claims
are limited to three attempts. Exhaustion is terminal FAILED/LEASE_EXHAUSTED.
Provider errors are terminal FAILED/EXTRACTION_FAILED; OCR failure never blocks
manual request entry. Multiple workers are supported without an in-memory queue.

Poppler rendering is limited to ten pages and 2500 pixels per side (45-second
process timeout); each Tesseract call has a 30-second timeout. Run workers under a
restricted OS identity/container with CPU/memory/process/network limits and no
unnecessary credentials. Temporary directories are private and removed on normal
completion. Reconcile abandoned private temporary files after crashes.

OCR is conservative labeled-text extraction, not a universal hospital form parser.
Only unambiguous labels/valid values enter extracted_fields. Raw text is protected
in PostgreSQL and never returned by the OCR API or audit payloads. ISO required-by
timestamps must carry a timezone; ambiguous dates stay unextracted. Confidence uses
conservative recognized-word lower bounds, not medical certainty. Users review all
fields. Deployers must validate their actual requisition layouts/language quality.

Retention for patient records, documents and raw OCR text must be configured by
an authorized organization policy before production. This increment invents no
retention period or medical rule. Configure encryption/TLS/backups for the database
and private object storage together.
