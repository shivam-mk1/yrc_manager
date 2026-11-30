# Phase3F validation

Prerequisite Phase3E:413 passed,zero skips,head0008. Local acceptance passed on2026-11-30.
First focused run:18 passed,1 failed,zero skipped. Failure in aggregate report:
converting a SQLAlchemy CursorResult directly to dict triggered its mapping protocol;
materializing the bounded aggregate rows fixes the TypeError. The permanent report
integration test caught this defect. Second run:6 unit+17 integration=23 passed,
zero failed/skipped. Expanded focused run:6 unit+27 integration=33 passed,zero failed/skipped.
No existing migration0001–0008 has been rewritten. No commit/push/Flutter or live
external provider acceptance is claimed. Raw logs/JUnit remain ignored under
backend/ci-artifacts/phase3c-phase3f-* and phase3f-focused-*.xml.


Full official gate: **142 unit+304 integration=446 passed**,zero failed/skipped,
199.64seconds,321 unsuppressed deprecation warnings (319 Alembic path splitting,
1 Starlette/httpx,1 AnyIO alias). pip check/Ruff passed. Fresh isolated-schema base
->0009 and dedicated database0008->0009 Alembic upgrade passed; PostgreSQL legacy
upgrade regression preserves unknown domain/attribution without inventing history.
Actual Uvicorn/live200/ready200/unauth auth-me401 passed. Compilation and git diff
--check passed. Baseline0001–0006 hashes unchanged;0007/0008 not rewritten.

Commands:preflight `python -m yrc.validate --preflight-only`; focused pytest
`tests/unit/test_event_task_contracts.py tests/integration/test_event_operations.py
--require-integration -ra`;`python -m alembic upgrade head`;
`python scripts/check_fresh_database.py --isolated-schema`;
`python scripts/http_smoke.py`;`python -m yrc.validate`;
`python -m compileall -q yrc tests migrations scripts`;`git diff --check`.
Full JUnit archived as phase3f-complete-results.xml in ignored ci-artifacts.
New source:events/tasks contracts/service/router,core operations helper,migration0009,
unit contracts and PostgreSQL event operations tests. Modified:main router registration,
readiness revision,volunteer consolidated sources/counts,README/API/architecture/checklist.
Unknown legacy domain records require explicit audited reconciliation before scoped
operations; no histories were deleted or fabricated. No live FCM or CI for new
uncommitted work is claimed. Flutter remains on hold.
