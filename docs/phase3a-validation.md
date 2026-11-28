# Phase 3A validation — passed at verified baseline

## Verified passing result

Commit `4a0f9af26ba52603adc012e7d05d82139c071a64`, user-verified
[run 46135594486](https://github.com/shivam-mk1/yrc_manager/actions/runs/46135594486):
**126 passed, zero skipped**, fresh PostgreSQL 16 migration through 0003, HTTP
liveness/readiness 200, Ruff and compilation passed. The local HEAD matched this
exact commit before Phase 3B work. This supersedes the failed run/local blockers
below. Live Tesseract/S3 deployment acceptance is not implied. Phase 3B has a
separate pending validation gate in phase3b-validation.md.

## Historical Phase 3A CI result and pypdf helper correction

The user supplied the actual result of [run 46134428687](https://github.com/shivam-mk1/yrc_manager/actions/runs/46134428687)
for commit `b6f7c6d2f7820cbb1cedd1389678af5fac20a50c`:

- Fresh PostgreSQL 16 migration **0003 passed**.
- Actual HTTP `/health/live` and `/health/ready` both returned **200**.
- **126 collected, 125 passed, 1 failed, zero skipped**.
- The failure was `test_active_and_encrypted_pdf_rejected`: pypdf 7.2.0 rejects
  the removed `PdfWriter.add_js()` test helper before reaching the upload assertion.
- The workflow's lint/compile step was **skipped**, not passed.

The helper now imports `JavaScript` from `pypdf.actions` and calls
`writer.add_open_action(JavaScript("app.alert('unsafe')"))`. The encrypted-document
branch and the shared HTTP 422 assertion for both branches are preserved.
The dependency range is `pypdf>=7,<8`: a supported major-version range, not a
downgrade or exact pin. The replacement API is documented in pypdf 7.0; 6.0 lacks
it, so the lower bound now matches the API the test uses. See the
[official PdfWriter API](https://pypdf.readthedocs.io/en/7.0.0/modules/PdfWriter.html#pypdf.PdfWriter.add_open_action).

Local retry, in the requested order: the focused test with `--require-integration`
then the complete suite with that flag both stopped with exit 4 because no test
database URL is configured. PostgreSQL socket connection was denied and dependency
installation remains blocked. Ruff could not run because it is unavailable;
compileall passed. The separately runnable unit suite passed all 45 cases.
Neither blocked database execution nor unavailable Ruff is reported as passed.

A new fully green CI run is still required. Phase 3B and Flutter remain on hold.
The historical local evidence below predates this CI run and is retained as such.

## Foundation evidence and synchronization

The user supplied successful foundation [run 46131165670](https://github.com/shivam-mk1/yrc_manager/actions/runs/46131165670):
73 passed (31 unit + 42 PostgreSQL), zero skipped, PostgreSQL 16 clean migrations to
0002, Uvicorn startup and HTTP health/readiness 200, unauthenticated auth/me 401,
Ruff/compilation passed. This is recorded as supplied CI evidence, not a new local run.

Before changes, local main and cached origin/main matched
`ce441824c5c0ee98cc773a3a00d40993feac63a7`. The only pre-existing working change,
`.gitignore` replacing `.env` with `*.env`, is preserved. Run-page/API fetches were
unavailable, and `git ls-remote origin HEAD` failed resolving github.com. Therefore
independent comparison against the run head SHA remains unresolved. No existing
work was reset, stashed, discarded or overwritten. No remote push/run is claimed.

## Current local results

| Check | Actual result |
| --- | --- |
| Unit tests | **45 passed**, including 14 new request/OCR contract cases |
| PostgreSQL integration collection | **81 collected**, including 39 new Phase 3A cases |
| Exploratory full suite | **45 passed, 81 skipped**; no new DB validation established |
| Required integration gate | **Failed**, exit 4: YRC_TEST_DATABASE_URL absent |
| Dependency/database preflight | **Blocked**, exit 2 |
| Python compilation, Flake8 (100-character limit), git diff whitespace | Passed |
| New migration 0003 / updated API against PostgreSQL | **Not executed locally** |
| New Phase 3A GitHub Actions run | **Not executed from this session** |
| Live Tesseract/S3 provider acceptance | **Not performed** |

The existing virtual environment lacks full runtime dependencies; reinstalling
`./backend[test]` again failed downloading setuptools within current restrictions.
Do not replace required packages with incompatible cached versions to manufacture
success. Existing workflow installs declared dependencies, migrates fresh PostgreSQL
16 to head 0003, starts the real API and executes all discovered tests with skips
forbidden. No extra service is needed for SQL-backed OCR jobs. Request tests use
real PostgreSQL and local private storage; only OCR outcomes and deliberate storage
failure use explicit test adapters. There is no database mock.

Local artifacts:

- [Unit output](evidence/phase3a-unit-tests.txt)
- [Exploratory output with all skips explicit](evidence/phase3a-local-tests.txt)
- [All 81 integration cases](evidence/phase3a-integration-inventory.txt)
- [Required gate failure](evidence/phase3a-integration-gate.txt)
- [Dependency/database preflight](evidence/phase3a-preflight.txt)

## New database/security test coverage prepared

Tests include verified upload/checksum/private permissions, PNG/JPEG/PDF decoding,
unsupported extensions, MIME/signature spoofing, path traversal, malformed and
active/encrypted PDF, empty/oversized bodies, unavailable storage, real database
failure rolling back asset/job creation with object cleanup, all five roles creating
requests, required fields/timezones, cross-uploader reuse and document/OCR denial,
minimized summaries, scoped Domain Lead access, future request-specific participation
policy seam, duplicate bytes/slips, OCR/file mismatch, unverified/wrong-type assets
(API and SQL triggers), success/partial/failure OCR with manual correction,
request/history transaction rollback, missing/revoked permissions, checksum/symlink
protection, crashed OCR lease recovery/exhaustion, cross-domain sensitive denial,
filters/pagination and creation without an extra domain-membership gate.

The participation test inserts a row solely to verify the read policy seam; it
implements no joining/tagging operation and does not establish Phase 3B completion.
OCR fixtures never claim the real OCR engine recognized those documents.

## Changes affecting persistence

Only new migration 0003 was added. 0001/0002 remain unchanged:

- 0001 SHA-256: c03b97ea374cd848438568d06e903eb91e1ce4532a98ad3fb7f64c8c12fa4970
- 0002 SHA-256: 5828850e97f9ade33c154c7bf0ea73a2cc945e71f0f6b04c5726a681f283dfd1

0003 adds verification/storage metadata, immutable verified asset identity,
per-uploader duplicate requisition protection, one request per slip, SQL enforcement
of owned verified REQUISITION_SLIP/OCR correspondence, nonblank required request
text, and durable OCR attempts/leases. Legacy assets are not silently verified.
See phase3a-design.md and phase3a-operations.md for rollout/reconciliation details.

## Remaining gate

Run the expanded GitHub Actions workflow on these changes and inspect JUnit,
startup/HTTP logs and migration log. Required: 45 unit + 81 integration = 126 passed,
zero skipped (unless more tests are subsequently added), fresh migration 0003,
actual readiness 200, Ruff/compilation. Any failure must be repaired and rerun.
Until that evidence exists, Phase 3A is not complete and Phase 3B/Flutter remain on hold.
