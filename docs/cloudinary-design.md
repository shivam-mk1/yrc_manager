# Public Cloudinary media design

Current working tree is the existing uncommitted Phases3D–3I implementation,head0013,
accepted locally with569 tests. Preserve all of it;do not rewrite0001–0013. Migrations0014/0015
extend the existing file/request/donor architecture. No commit,push or Flutter work.

## Deliberate visibility and compatibility

Requisition page images and donor profile images uploaded in Cloudinary mode are PUBLIC.
Anyone obtaining the HTTPS delivery URL can access the image without authentication.
This intentionally changes the earlier private-requisition policy for new public media.
API upload/document enumeration still requires authenticated/scoped membership;patient
and donor contact data remain protected. Existing donation evidence,notice attachments,
backups and other private objects never use this provider. Legacy private assets remain
private;no migration uploads them,changes their bytes or makes historical URLs public.

YRC_PUBLIC_MEDIA_BACKEND=cloudinary selects public uploads at the existing requisition
route and new typed document route. Default disabled preserves private IMAGE compatibility
but rejects new valid PDFs503 rather than storing originals. Unsafe PDFs still fail422.
The explicit public endpoint requires the provider. Old private PDFs remain recoverable
historical references for manual operator conversion;HTTP original delivery returns409,
so old bytes are preserved without exposing original PDFs.

## Schema and data flow

file_assets gains Cloudinary public_id,secure_url and image dimensions,and DONOR_IMAGE
type;existing verified metadata remains immutable. Only verified image assets of the
two intended types can use backend cloudinary. Public IDs contain only fixed purpose
folder plus64 CSPRNG hex characters;URLs are HTTPS Cloudinary versioned image URLs.

requisition_documents records uploader,original filename/MIME/size/source SHA256,
page_count,state,timestamps and optional unique blood_request_id. Uploads precede request
submission,so request linkage is initially NULL. requisition_document_pages links each
document's ordered page_number to a unique existing file_assets row. A public document
must have exactly1..10 contiguous verified Cloudinary image pages at transaction commit(PDF renders are PNG;direct images retain type).
Document/page metadata is immutable;request linkage is one-time and bidirectionally
checked with blood_requests.requisition_document_id. Existing requisition_file_id remains
the first-page compatibility anchor,not the entire document. OCR job references the
document and anchor;one job per public document. New requests require reviewed fields,
owned verified pages and matching OCR;failed OCR still permits manual input.

Backfill existing blood_requests into LEGACY_PRIVATE documents without changing files
or request identities. Legacy single images can have one ordered private page;legacy
PDF originals retain their legacy-file reference and unknown page_count(NULL),rather
than pretending a PDF is one raster page. Original metadata/hash remain NULL if unknown.
Those PDFs require explicit operator conversion later;no silent destructive conversion.

## Rendering and provider

Use official cloudinary SDK behind PublicMedia(upload/read/delete),injected at routers
and OCR workers;no business-service SDK calls. Credentials are per-call server settings,
not global SDK state or responses. Validate enabled config without exposing secrets.
Use image resource type,public upload delivery,overwrite=false,random folder IDs.
Direct PNG/JPEG bytes/types are preserved;only PDFs render to PNG. No incoming conversion.
Read only validated HTTPS Cloudinary URLs,without redirects,with byte/time limits;
verify stored size/hash. Preserve direct original PNG/JPEG bytes and embedded metadata,as explicitly required.

Validate original extension,MIME,signature,parser limits,active/encrypted PDFs using
existing security validator. PyMuPDF(fitz) actually rasterizes all pages at configurable(default200)DPI,RGB,
white background,annotations enabled,rotation respected,full media-box edges preserved.
Render/upload sequentially;one rendered page in memory,with page/pixel/output-byte and
total-output bounds. Serialize fitz operations in-process because PyMuPDF is not
thread-safe. Original PDF and rendered byte buffers are not saved to storage/tempfiles.

References:[Cloudinary upload API](https://cloudinary.com/documentation/image_upload_api_reference),
[PyMuPDF page rendering](https://pymupdf.readthedocs.io/en/latest/page.html).
Free plans have storage/transformation/bandwidth quotas;operators must monitor them.

## Transaction safety and donor replacement

Provider uploads precede SQL. Track acknowledged upload receipts. Failure before SQL
or acknowledged rollback before any commit attempt permits deletion of those objects.
Never infer rollback from a fresh negative query. Any commit attempt with uncertain
outcome retains new objects and never deletes the old donor image. Safe structured
logs contain event code,operation UUID and random public ID only;cleanup failures are
reported as failures,not swallowed success. Unacknowledged provider uploads are retained
for operator reconciliation,not assumed absent.

Donor image upload requires donor.manage and managed domain,existing donor version,
active donor,and optional expected-image/version conflict guards. No new donor identity
or contact permissions. Replacement creates a new verified asset,updates profile and
immutable image history/audit transactionally,and queues deletion of the old image.
Deletion only follows acknowledged replacement commit. SQL blocks reattaching retired
assets;durable deletion requests can be retried by a bounded operator command,using
only known committed retirement records,never a negative reference query. Current
profile URLs are never synchronously deleted after uncertain commits.

## OCR and API

OCR worker loads each document page in order and calls the existing OCR provider once
per image. Existing field validation remains shared. Combine protected raw text with
explicit page boundaries;merge nonconflicting fields deterministically,omit conflicts
for manual review. Per-page status/confidence/errors are protected extraction metadata.
A page failure does not skip later pages;whole extraction is PARTIAL/FAILED as appropriate.
No raw text in ordinary API responses. Legacy single-file OCR remains supported.

POST /files/requisition-documents typed upload response:document_id,source metadata,
page_count,pages[{page_number,asset_id,url}],id(first anchor),ocr_extraction_id/status.
GET /files/requisition-documents/{id} owner or existing request-sensitive access.
POST /requests accepts document reference or legacy anchor;detail includes authorized
document/page URLs. POST /donors/{id}/image accepts binary JPEG/PNG plus filename and
expected donor version;donor summary/detail includes current image URL/asset ID only.
No public ID,API key or secret is exposed. Cloudinary503 failures have generic messages.

## Acceptance

Real PostgreSQL tests for normalized order/count/FKs/ownership/reuse/legacy backfill,
request and OCR links,concurrent donor replacement,immutable history and rollback.
Deterministic injected provider with real rendering/images/SQL for success/partial
upload/render failures/cleanup/commit uncertainty. SDK unit tests verify actual signed
upload arguments,HTTPS response validation and destroy failure semantics. Multi-page
OCR conflicts/failures/order and source/raw privacy;all existing569 tests preserved.
Fresh base->0015,actual0013->0014->0015 upgrade,real HTTP,pip check,Ruff,compile,diff/secret checks.
Live Cloudinary account acceptance remains deployment-dependent without credentials.


Final review additions before acceptance:donor image changes require matching attributed
history at SQL commit,and retired-asset attachment/retirement share a file-row lock.
Existing private requisition compensation was corrected to acknowledged-rollback-only;
its real PostgreSQL uncertain-commit regression preserves readable files after late
commit. Uvicorn query filtering prevents filename/contact-query access-log leaks.
No existing security assertions were weakened;current-head backup/restore assertions
use SCHEMA_REVISION rather than literal0013 while historical revision tests remain pinned.

Repository-state note:at task start HEAD was97437f6 with the prior124-file worktree.
During validation an external commit b731b0d(phase3d to3i) recorded that prior work.
Cloudinary edits stayed uncommitted;no commit,push,reset or branch change was performed
by this task. Existing0001–0013 migrations now also match that committed baseline.


Final requirement review:the draft normalized direct images to PNG and had fixed render
limits. This was corrected before handoff:direct image bytes/mime/size/SHA remain original,
and bounded page count/DPI/pixel/dimension settings are exposed. Because0014 was already
applied,a new0015 extends JPEG metadata;0014 was not rewritten. Its existing PNG data is
preserved and a real upgrade regression verifies that. New HTTP PDFs cannot fall back
to original private storage;the old valid-PDF test now explicitly configures its injected
public provider while retaining its201 assertions and all active/encrypted422 assertions.

Folder placement follows official account modes:dynamic uses asset_folder plus an
explicit unchanged public-ID path;fixed uses that path directly. Default dynamic matches
new free accounts;YRC_CLOUDINARY_FOLDER_MODE selects legacy fixed behaviour. SDK unit
tests assert both modes so folder organization is not merely a URL prefix.
