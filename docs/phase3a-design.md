# Phase 3A design recorded before implementation

Preserve migrations 0001/0002. Forward migration 0003 adds verified_at and storage_backend
on assets (old metadata remains unverified), durable OCR attempts/leases, one request
per slip, per-uploader requisition checksum deduplication, and database checks for
verified REQUISITION_SLIP type/creator ownership/OCR correspondence. Confirmed fields
stay in blood_requests; extraction fields/confidence/raw text stay in ocr_extractions.
Existing records must be reconciled rather than silently marked verified.

Uploads accept a bounded binary request body, validate extension, claimed MIME,
signature and complete parser decoding. JPEG/PNG/PDF only; reject encrypted/active
PDFs and image decompression bombs. Random object keys, SHA-256, local 0700/0600
storage outside served paths, atomic writes and authorized proxy downloads. S3 is
optional/configured explicitly; no public URLs or bucket credentials returned.
An object is stored before its asset/extraction rows commit. Known rollbacks clean
up objects; uncertain database availability leaves an inaccessible private orphan
for operator reconciliation rather than deleting a possibly committed document.

Durable OCR jobs use SQL row leases and SKIP LOCKED, bounded attempts, lease recovery
and fenced completion. Default disabled provider records FAILED, never fake values.
Selected real engine: Tesseract 5 CLI TSV plus Poppler PDF rendering, configured by
operator; process timeouts, page and pixel limits. Run workers as restricted processes
with OS CPU/memory limits. Tests inject deterministic providers only, with real DB.

POST /requests submits reviewed final data directly to OPEN; no approval stage.
Failed/pending OCR never blocks complete manual submission. One slip per request;
creator must own uploaded verified slip. Domain must be active; every request.create
holder may report a requirement without an extra domain-membership gate. Domain
membership restricts management/sensitive access instead. All request.view users get minimized
summaries. Creator and scoped request.manage holders get patient/contact/documents;
future active request participation can grant only request-specific sensitive access.
No tagging or joining endpoint is introduced in 3A. OCR preview is uploader-only;
raw text is not returned by public API. History returns safe creation/status events.
