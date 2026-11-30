# Phase 3D validation

Baseline: accepted commit 97437f641529cb8e2d361aaadc57674c086823ea, user-verified
successful CI run 46365600188, 119 unit +240 integration =359 passed, zero skips.
Local branch/HEAD/origin main matched that commit before implementation. No commit,
push, branch change, Docker action or Flutter work is authorized or performed.

## Current local evidence

- Installed declared backend[test] in project .venv; pip check passed.
- Preflight passed; actual PostgreSQL16.15 connectivity and current database/user
  verified for dedicated validation/test databases (credentials never logged).
- Focused tests: 11 unit +20 integration =31 passed, zero failed/skipped.
- Dedicated validation database upgraded 0006 ->0007 using real Alembic.
- Fresh isolated-schema base ->0007 passed; existing public tables preserved.
  This validates all DDL against a fresh schema on PostgreSQL16; CI retains its
  stricter default empty-database migration gate.
- Real Uvicorn: GET /health/live 200, GET /health/ready 200,
  unauthenticated GET /api/v1/auth/me 401.
- Worker --health: database reachable, configured provider disabled.
- Complete official gate: **130 unit +260 integration =390 passed**, zero failed,
  zero skipped; 273 deprecation warnings, 159.19 seconds. All baseline tests retained.
- Ruff, Python compilation and git diff --check passed. Baseline migration hashes
  0001–0006 are unchanged. Complete JUnit archived as phase3d-complete-results.xml.
- Warnings are unsuppressed: 271 Alembic path_separator compatibility notices,
  one Starlette/httpx transition notice and one AnyIO BlockingPortal alias notice.
  They do not represent failed tests; dependency compatibility work remains separate.

Commands (from backend with project .venv and private test environment):
`python -m pip install -e '.[test]'`; `python -m yrc.validate --preflight-only`;
`python -m pytest tests/unit/test_push_contracts.py tests/integration/test_delivery.py
--require-integration -ra`; `python -m alembic upgrade head` (0006 ->0007);
`python scripts/check_fresh_database.py --isolated-schema`;
`python scripts/http_smoke.py`; `python -m yrc.validate` (pip check/Ruff/full suite);
`python -m yrc.modules.notifications.worker --health`;
`python -m compileall -q yrc tests migrations scripts`; `git diff --check`.

Local Phase 3D acceptance passed on 2026-11-30. Live provider deployment remains
unaccepted. No new commit/CI run is claimed; future authorized delivery must rerun CI.

Focused coverage: notification/outbox atomicity, dedupe, existing tag regression,
concurrent claims, lease fencing/recovery, final-attempt expiry, disabled retention,
retry/dead-letter, invalid token handling, stale device version, partial send retry,
registration limits/capacity/ownership, immutable SQL history, legacy 0006 upgrade,
OpenAPI privacy and explicit ops permission. Baseline 0006 upgrade regression now
explicitly targets 0006 rather than evolving head; its assertions are unchanged.

Raw logs/JUnit reside under ignored backend/ci-artifacts (phase3c-phase3d-* logs,
phase3d-focused-3.xml) and the ignored append-only root phase3c-validation-run.log.
Original evidence was preserved before any standard artifact was overwritten.
No live FCM, S3, Tesseract or production deployment is claimed. Push defaults to
DISABLED with retained work; terminal dead letters require operator diagnosis.
