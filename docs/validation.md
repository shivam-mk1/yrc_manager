# Validation evidence

## Foundation — passed in GitHub Actions

The user supplied successful run evidence for
[run 46131165670](https://github.com/shivam-mk1/yrc_manager/actions/runs/46131165670):

- 31 unit + 42 real PostgreSQL integration tests: **73 passed, zero skipped**.
- Fresh PostgreSQL 16 database migrated through `0002`.
- Actual Uvicorn startup succeeded.
- HTTP `/health/live` 200, `/health/ready` 200, unauthenticated `/api/v1/auth/me` 401.
- Ruff and Python compilation passed.

This supersedes the older blocked local reports retained under `docs/evidence/`.
The run page/API could not be fetched in this session, so these are explicitly
user-supplied CI results, not a locally repeated execution. At Phase 3A start,
HEAD and cached origin/main both pointed to
`ce441824c5c0ee98cc773a3a00d40993feac63a7`; existing foundation files had no
uncommitted edits. The pre-existing `.gitignore` change was preserved. Independent
comparison with the run's head SHA remains pending access to run metadata/the SHA.

## Phase 3A — implemented, validation pending

Forward migration `0003`, private requisition upload/download, durable OCR worker,
reviewed request creation, filtered summaries, scoped details and history are
implemented. No Flutter, tagging, matches, donations or goodies endpoints were added.

Local results and the pending CI gate are recorded in `phase3a-validation.md`.
A successful foundation run does **not** validate new Phase 3A changes. Phase 3A
is not complete until migration 0003 and the expanded suite pass real PostgreSQL
in GitHub Actions with zero skipped tests.

The phase-specific tests use real PostgreSQL and private local storage. Only the
OCR provider and storage-failure adapter are deterministic injected test adapters;
no database is mocked. Real Tesseract/S3 deployment configuration requires separate
provider acceptance; no production provider success is claimed.
