# Cloudinary public-media setup and operations

Requisition-page images and donor profile images uploaded through this integration are
PUBLIC. Anyone with a delivery URL can view/copy the image without authentication.
Backend authentication still controls uploads and record enumeration;it cannot make a
public Cloudinary URL private. Patient/contact metadata and raw OCR are still scoped.
Donation evidence,notice attachments,backups and other private assets retain their
existing local/S3 private adapters. No existing private file is automatically published.

## Configure

Install declared dependencies in the project virtualenv:

```bash
python -m pip install -e './backend[test,backup]'
python -m pip check
```

Official Cloudinary SDK and PyMuPDF are base dependencies. Cloudinary1.47.0 and
PyMuPDF1.28.2 were resolved locally;declared compatible ranges are in pyproject.toml.
No global installation or real credential is required for automated provider tests.

Privately set the following in the API/OCR worker environment or ignored .env:

```dotenv
YRC_PUBLIC_MEDIA_BACKEND=cloudinary
CLOUDINARY_CLOUD_NAME=
CLOUDINARY_API_KEY=
CLOUDINARY_API_SECRET=
```

Create/sign in to a Cloudinary account and select its product environment. Find the
cloud name on the Console Dashboard and key/secret under Settings > API Keys. Copy them
privately into the corresponding server variables. Restrict the key/folders according
to your plan and rotate it through the same page;do not enable an unsigned upload preset.
See [official credential instructions](https://cloudinary.com/documentation/developer_onboarding_faq_find_credentials).
Fill credentials through your secret manager/local private editor,never chat or Git.
Enabled configuration rejects missing/blank credentials or invalid cloud names at
settings validation. The SDK signs server uploads using explicit per-call credentials;
Flutter receives only public HTTPS delivery URLs,never API key/secret or SDK responses.
No signed delivery URL or frontend upload preset is required. Upload resource type is
image,delivery type upload,original PNG/JPEG format,overwrite=false. Public IDs are fixed purpose
prefixes plus64 random hex characters: yrc/donor-images and yrc/requisition-pages.
Folders/prefixes contain no names,roll numbers,phones,emails or source filenames.
YRC_CLOUDINARY_FOLDER_MODE defaults dynamic for new accounts:the SDK sends asset_folder
for Media Library placement while retaining the full public-ID path without adding the
prefix twice. Set fixed only for a legacy fixed-folder product environment;the public-ID
path then creates/organizes folders directly. See
[Cloudinary folder modes](https://cloudinary.com/documentation/folder_modes).

YRC_PUBLIC_MEDIA_BACKEND defaults disabled for compatibility with existing installations.
The explicit public-document endpoint returns503 while disabled. The old requisition
route retains private IMAGE compatibility while disabled,but valid new PDFs fail503
instead of storing an original. Unsafe/encrypted PDFs still fail validation. All NEW
PDF ingestion requires configured public-image storage and uploads PNG pages only.
Legacy original PDFs remain private references for explicit operator conversion. Their
HTTP content route returns409(requires conversion),rather than delivering an original.
Authorized operators can recover stored originals for migration;they are never uploaded
to Cloudinary or automatically made public.

Keep YRC_STORAGE_BACKEND independent;local private storage is available without AWS.
Changing public-media settings does not turn donation photographs or other private
assets into Cloudinary resources. Optional S3/backups/FCM settings remain independent.
Restart API and OCR workers after changing cached settings.
Run `alembic upgrade head` from backend/ after reviewing migrations0014/0015 and backing up
through your approved process. API/OCR readiness now expects0015.

## Resource limits and PDF handling

- Source body:YRC_UPLOAD_MAX_BYTES(default10MiB).
- PDF:YRC_REQUISITION_PDF_MAX_PAGES(default10,configurable1..10). Existing parser/SQL
  safety ceiling10 is preserved;raising it requires a reviewed forward migration.
  Active-content/signature/encryption validation is preserved.
- Actual rendering:PyMuPDF via fitz,YRC_REQUISITION_RENDER_DPI(default200,72..300),RGB PNG,white background,annotations enabled,
  rotation respected,full media-box edges rather than silently cropped content.
- Render/upload pages sequentially;no collection of all rendered pages is held in memory.
  Original PDF and rendered bytes are never written to permanent/temp storage by this
  public path. The generator is explicitly closed on failure.
- Image pixels:YRC_PUBLIC_IMAGE_MAX_PIXELS(default16000000,configurable1..16000000).
  Dimensions:YRC_PUBLIC_IMAGE_MAX_DIMENSION(default10000,configurable1..10000 per axis).
  These limits apply to rendered pages and direct donor/requisition images.
- Direct JPEG/PNG images are validated,then uploaded byte-for-byte without conversion,
  resizing,metadata stripping or orientation rewrite. Original type,size and SHA256
  remain exact. Embedded metadata/alpha are therefore public too. Animated inputs are
  rejected rather than silently dropping frames;white background applies to rendered PDFs.
- Public delivered image:YRC_PUBLIC_IMAGE_MAX_BYTES(default10MiB).
- Total rendered bytes:YRC_REQUISITION_RENDER_MAX_BYTES(default50MiB).
- Network reads/uploads/deletes have bounded time/byte handling;redirects and nonmatching
  Cloudinary HTTPS URLs are rejected. Stored delivered-byte SHA256/size are rechecked.
  Delivered bytes must match uploaded bytes,so incoming/default transformations cannot
  silently change images or handwriting. Disable account/preset transformations and
  delivery optimizations that alter original bytes. The SDK requests no conversion.
  See [original upload behaviour](https://cloudinary.com/documentation/eager_and_incoming_transformations). PDF operations are serialized within the process.

Cloudinary free plans have finite storage,transformation and bandwidth quotas. Monitor
usage in the account dashboard and configure operational upload limits appropriately.
Quota/network/provider failures return503 and cannot create successful DB references.
A free plan is not an unlimited storage/bandwidth commitment. See
[Cloudinary upload documentation](https://cloudinary.com/documentation/image_upload_api_reference).
No live account was configured or contacted by automated acceptance tests.

## Data migration

0014(normalized documents) and0015(original JPEG support) preserve all existing file_assets and blood_requests.requisition_file_id values.
The latter becomes a first-page compatibility anchor for public documents;the complete
ordered set lives in requisition_documents/requisition_document_pages. New document
creation precedes request submission and does not itself create a requirement.

Existing request references receive LEGACY_PRIVATE document metadata. Existing image
files can be represented as one private page. A legacy PDF remains referenced by
legacy_file_id with page_count=NULL/pages=[];its actual raster page count is unknown.
Missing historical hashes remain unknown. No verification or public delivery is invented. Applied0014 remains unchanged;0015
extends verified image metadata to original JPEG as well as PNG. Existing0014 PNG
assets/documents/history remain unchanged. If any draft0014 direct JPEG was previously
converted to PNG,its PNG remains historical data;recovering the original requires an
explicit re-upload,not fabricated source bytes.
Request created_at/updated_at are preserved during atomic metadata backfill;only the
update_timestamp trigger is suspended/re-enabled within that transaction,with all
security/ownership guards still active. Unverified or mismatched old references retain
original relationships and need operator reconciliation before normalized linkage.

Identify pending legacy work with an authorized parameterized database query over
requisition_documents where storage_mode=LEGACY_PRIVATE. Conversion of existing PDF
originals is NOT automatic:review public disclosure,verify original private bytes,
render all pages and migrate through a separately reviewed operation. Do not edit
immutable pages/history or delete originals just to simplify migration. Ordinary API
request creation does not reassign already-used legacy documents.

## OCR

Run the existing `python -m yrc.modules.ocr.worker` separately. Cloudinary credentials
must be available to this worker when it consumes public documents. It fetches every
ordered page,verifies integrity and invokes the configured OCR provider for each page.
Per-field validation is shared with legacy single-file OCR. Text has explicit PAGE
boundaries and bounded per-page length so later boundaries are retained. Nonconflicting
fields merge deterministically;conflicting values are omitted for manual review.
Page failures do not skip subsequent pages. Status is PARTIAL with usable partial
fields,FAILED without usable fields;disabled OCR remains NOT_CONFIGURED. Manual entry
still creates a valid request only when all mandatory reviewed fields are supplied.

GET /ocr/{id} includes protected page_results/document reference,not raw page text.
Raw OCR text is SQL-only sensitive extraction data. No original PDF extraction is used
for new public documents;legacy single-file OCR continues to support old records.

## Cleanup and uncertainty

Uploads occur before SQL. Acknowledged uploaded objects are deleted on a later upload/
render failure or a positively acknowledged rollback BEFORE any commit attempt. No fresh
negative query proves an uncertain transaction cannot still commit. Failed/unacknowledged
commit or rollback retains objects,including donor replacements;the legacy private
requisition uploader now follows this same rule. Provider upload acknowledgement loss
also retains that uncertain object and logs a safe random ID for review.

Structured logs report operation UUID,random object ID and outcome code only. Failed
cleanup is explicitly CLEANUP_FAILED_RETAINED;unknown upload/commit is UNCONFIRMED or
UNCERTAIN_RETAINED. No original filename,contact,OCR text,credential or SDK exception
message is logged. Uvicorn access-query filtering removes filenames/contact searches
from standard access logs while retaining route/method/status. Apply equivalent
query redaction to any upstream reverse-proxy/access logs.

Donor image replacement commits new asset/profile/history/audit and an old-image
retirement request in one transaction. Only acknowledged commit permits deletion of
that previous image. SQL prevents reattaching retired resources and requires attributed
append-only image history. Failed deletion remains durable PENDING with safe error.
Retry only committed retirements using the operator utility from backend/:

```bash
python -m yrc.modules.public_media.cleanup                 # dry-run/count only
python -m yrc.modules.public_media.cleanup --apply --limit 10
```

The command is bounded(1..25 attempts) and never inventories/deletes unknown orphans.
Cloudinary destroy requests invalidate CDN copies,but cached/copied public images may
remain accessible;DELETED means provider acknowledgement,not instantaneous global erasure.

For unknown orphan review:use safe logged random public IDs,provider inventory and
file_assets.cloudinary_public_id to correlate references. Do not remove an old/unlisted
object based only on age or a single negative SQL query. A transaction may still commit.
Preserve objects until all writers are fenced,in-flight/prepared transactions resolved,
references checked under that fence and an operator explicitly approves exact deletions.
The Phase3I private inventory does not manage Cloudinary objects. Public-orphan deletion
remains operator-assisted;no automatic unsafe cleanup is claimed.

## Deployment acceptance

Automated tests replace external Cloudinary calls only;they use real PNG/PDF rendering,
PostgreSQL transactions,migrations,OCR orchestration and HTTP APIs. Configure a separate
test Cloudinary account for live acceptance:upload synthetic multi-page PDF/JPEG/PNG,
check every unauthenticated HTTPS page URL and checksum,OCR/manual review,donor replacement,
provider deletion/invalidations and quota/network failure behaviour. Never use real
patient/donor documents for test acceptance. The2026-12-02IST live-account run passed
actual JPEG/PNG/PDF HTTP workflows,public delivery,donor replacement and confirmed
cleanup;see cloudinary-validation.md. Controlled faults verified rollback/late-commit
safety;actual provider outage and quota exhaustion were not induced.

Database backups preserve Cloudinary references/metadata,not external image bytes.
Arrange provider/media retention separately;restoring SQL cannot recover an image that
was deleted from the provider. No external media-backup guarantee is implied.

## Strict fresh-database acceptance

The operator provisioned yrc_cloudinary_fresh_validation,and the documented strict
whole-empty-database procedure **PASSED on2026-12-02IST**:actual base->0015 migrations,
catalog/integrity checks,Uvicorn HTTP200/200/401 and graceful shutdown. Complete evidence
is retained under backend/ci-artifacts/whole-database-20261201T201249Z/;see the dated
results in cloudinary-validation.md. The database now contains the migrated schema
and is retained for review;do not rerun an empty-database check against it.

The local dedicated PostgreSQL16.15 role still lacks CREATEDB and superuser privileges.
The previous administrator probe returned `sudo: a password is required`;the operator
resolved provisioning without changing application-role privileges. The procedure
below remains the reference for a future independently provisioned empty target.
Do not grant the application role CREATEDB,change server security,overwrite either
dedicated database,or use an unrelated database to bypass this limit.

An authorized operator can run this from the host terminal,not by sending a password
in chat:

```bash
sudo -u postgres psql -p 5433 -d postgres
```

Check first:

```sql
SELECT datname, pg_get_userbyid(datdba) AS owner
FROM pg_database WHERE datname = 'yrc_cloudinary_fresh_validation';
```

Only if no row exists,create the new empty test database:

```sql
CREATE DATABASE yrc_cloudinary_fresh_validation OWNER yrc_phase3c;
```

If it already exists,inspect ownership/contents and stop if it is not a safe empty
validation database. Never drop or overwrite it. Then,from the repository root with
the existing private .env and .venv,run the actual strict migration and HTTP scripts:

```bash
.venv/bin/python - <<'PY'
import os
import subprocess
import sys
from pathlib import Path
from dotenv import dotenv_values
from sqlalchemy.engine import make_url

root = Path.cwd()
env = dict(os.environ)
env.update({k: v for k, v in dotenv_values(root / '.env').items()
            if v is not None and (k.startswith('YRC_') or k.startswith('CLOUDINARY_'))})
url = make_url(env['YRC_DATABASE_URL'])
assert url.host == '127.0.0.1' and url.port == 5433
assert url.username == 'yrc_phase3c' and url.database == 'yrc_phase3c_validation'
env['YRC_DATABASE_URL'] = url.set(database='yrc_cloudinary_fresh_validation').render_as_string(hide_password=False)
env['YRC_ENVIRONMENT'] = 'test'
env['YRC_ALLOW_TEST_DATABASE'] = '1'
env['YRC_PUBLIC_MEDIA_BACKEND'] = 'disabled'
for script in ['scripts/check_fresh_database.py', 'scripts/http_smoke.py']:
    result = subprocess.run([sys.executable, script], cwd=root / 'backend', env=env)
    if result.returncode:
        raise SystemExit(result.returncode)
PY
```

This derives the credential privately without printing it or rewriting .env. The fresh
script refuses any existing user tables and checks PostgreSQL16 plus the actual head.
Preserve its results as evidence only after it runs;do not pre-mark this gate passed.
The temporary CI PostgreSQL16 service runs the same strict default script on delivery,
but there is no new remote CI result for the uncommitted Cloudinary work yet.

After recording the strict migration/startup results and stopping the temporary API,
the authorized administrator may remove **only the database they created for this
acceptance run**. First verify the exact name and owner from the host psql session:

```sql
SELECT datname, pg_get_userbyid(datdba) AS owner
FROM pg_database WHERE datname = 'yrc_cloudinary_fresh_validation';
```

Only when its creation for this run is established and the application has stopped:

```sql
DROP DATABASE yrc_cloudinary_fresh_validation;
```

Do not use FORCE,terminate unrelated connections,or delete an existing database merely
because its name matches. If provenance or cleanup authority is uncertain,retain it
and report the pending authorized cleanup. Never drop either existing dedicated database.

## Historical acceptance prerequisites checked on 2026-12-01

At that time,the actual Settings configuration selected public-media `disabled`;cloud name,
API key and API secret were all absent. Therefore that check claimed no live upload,
public delivery or Cloudinary deletion. Privately populate the four variables in Configure
above and set YRC_CLOUDINARY_FOLDER_MODE to the account's actual mode(default dynamic).
Do not send secrets in chat. Automated HTTP/provider tests are intentionally not a
substitute for a synthetic live-account run. No synthetic source documents or remote
assets were created while credentials were absent.

## Live acceptance completed on 2026-12-02 IST

Actual Settings selected Cloudinary with all credentials present;official SDK ping
authenticated successfully. The credentials file remained ignored,untracked and
unchanged. Live actual HTTP JPEG/PNG documents,two-page200DPI PDF rendering,public
image delivery,request linkage and donor JPEG->PNG replacement passed. All13 run
resources were confirmed as images through the Cloudinary resource API and fetched
without authentication before deletion. Full evidence is under ignored
backend/ci-artifacts/live-cloudinary-20261201T202333Z/;see cloudinary-validation.md.

For repeat synthetic acceptance,use an owned disposable schema in the accepted fresh
database,following the existing integration fixture isolation/cleanup pattern. Do not
put disposable records into normal application tables and then disable immutable
history triggers to erase them. Scope real database sessions to the test schema;
retain actual authentication/domain grants,RBAC and the configured real provider.
The supported asset folders remain yrc/requisition-pages and yrc/donor-images;track
exact random IDs privately rather than inventing an unsupported folder prefix.

Record every attempted upload and acknowledgement. Confirm public image bytes and
resource metadata before retiring it. After the run,stop all owned writers,resolve
any uncertain transaction,and preserve evidence before removing only the owned schema.
Delete only positively identified run assets with confirmed upload provenance and
resolved SQL outcomes;retain uncertain assets for reconciliation. This run confirmed
13/13 exact-ID destroy responses(result=ok) plus resource API NotFound,with no dangling
references or run schema. The acceptance database remains at0015 and its public data
is unchanged. No normal validation database connection or broad resource deletion is
part of this procedure. Account quota/retention and global cache erasure remain
operational boundaries;these results are not a production deployment approval.
