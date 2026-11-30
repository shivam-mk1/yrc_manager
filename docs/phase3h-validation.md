# Phase3H validation

Prerequisite Phase3G local acceptance:150 unit+331 integration=481 passed,zero skips,
head0011. Phase3H acceptance in progress. Initial focused run:27 passed,2 failed,zero
skips:one new helper call used positional params instead of declared kwargs;one scoped
all-active input reached its SQL guard before service validation,resulting409 rather
than422. Corrected helper invocation and validated scope before insert;assertions kept.
Second run29 passed;expanded run41 passed;final focused45 passed,zero failed/skipped.
Includes scheduling/lease-free crash recovery via SQL locks,authority revocation,
blocked retries/rescheduling,missed expiry,concurrent claims/ack,private file integrity/
rollback,SQL guards,target combinations,legacy access preservation and binary/CSV
OpenAPI. Raw ignored logs/JUnit under backend/ci-artifacts/phase3c-phase3h-*.
No commit,push,branch/Docker/Flutter actions. No live FCM/S3 acceptance claimed.


## Final local acceptance at0012 (2026-11-30)

**163 unit+363 PostgreSQL integration=526 passed**,zero failed/skipped,267.85seconds.
390 unsuppressed warnings:388 Alembic compatibility notices,1 Starlette/httpx,1 AnyIO.
Focused45 passed;pip check/Ruff passed. Fresh isolated-schema base->0012 and actual
existing dedicated validation DB0011->0012 Alembic upgrade passed. Legacy upgrade
regressions preserve current all-active/role-filter access,unknown publication times
and hidden unknown unpublished lifecycle,without fake delivery/history. Actual
Uvicorn live200/ready200/unauth auth-me401 passed. Compilation and git diff --check
passed. Migrations0001–0011 preserved. No production/provider delivery is claimed.

Commands:preflight `python -m yrc.validate --preflight-only`;focused pytest
`tests/unit/test_notice_contracts.py tests/integration/test_notice_operations.py
--require-integration -ra`;`python -m alembic upgrade head`;
`python scripts/check_fresh_database.py --isolated-schema`;`python scripts/http_smoke.py`;
`python -m yrc.validate`;`python -m compileall -q yrc tests migrations scripts`;
`git diff --check`. JUnit archived as phase3h-complete-results.xml (ignored).
New files:notices contracts/router/service/repository/files/scheduler,migration0012,
CSV safety helper,durable-job authority helper and notice unit/PG regressions. Modified:
worker scheduling dispatch,main routes,readiness/settings,.env.example,README/API/
architecture/checklist/design/evidence. Private objects after DB attachment failure
are intentionally retained;automatic orphan deletion remains unavailable pending safe
operator reconciliation. Live FCM/S3 and final exact-SHA CI remain unverified.
