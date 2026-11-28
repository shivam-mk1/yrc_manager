# Validation evidence by increment

## Foundation

User-supplied successful [run 46131165670](https://github.com/shivam-mk1/yrc_manager/actions/runs/46131165670):
31 unit + 42 PostgreSQL integration tests = 73 passed, zero skipped, fresh PostgreSQL
16 revision 0002, actual Uvicorn/HTTP, Ruff and compilation passed.

## Phase 3A — verified baseline

User-verified commit `4a0f9af26ba52603adc012e7d05d82139c071a64` and
[run 46135594486](https://github.com/shivam-mk1/yrc_manager/actions/runs/46135594486):
45 unit + 81 PostgreSQL integration tests = **126 passed, zero skipped**, fresh
PostgreSQL 16 revision 0003, HTTP liveness/readiness 200, Ruff and compilation passed.
Local HEAD matched this exact supplied baseline before Phase 3B. Earlier failed-run
reports are retained historically in phase3a-validation.md and ci-validation.md.
Live Tesseract/S3 deployment acceptance is not implied by adapter/test success.

## Phase 3B — implementation present, required gate pending

See [Phase 3B validation](phase3b-validation.md). Baselines 0001–0003 and all existing
tests remain unchanged. Local unit/limited offline PostgreSQL SQL checks are separate
from required Alembic/API/integration/concurrency validation. Skipped or blocked
checks do not count as passed. No Phase 3B commit/push/CI success is claimed and no
next increment should begin before all required gates pass.
