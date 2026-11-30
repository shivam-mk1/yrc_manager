# Phase 3E validation

Prerequisite Phase3D local gate:130 unit+260 integration=390 passed, zero skips.
Phase3E local acceptance passed on 2026-11-30. Migration0008
upgraded the dedicated validation database from0007 using actual Alembic. Preflight
passed. First focused run:6 unit+13 integration=19 passed, zero skipped. Expanded
focused security/migration run:101 passed, zero failed/skipped.

Existing security assertions are preserved. Three legacy setup SQL DELETEs of
user_domains now deactivate membership to model the same loss of scope under the
new no-deletion lifecycle policy. Baseline0001–0006 migrations remain immutable.
Raw evidence is ignored under backend/ci-artifacts (phase3c-phase3e-* logs/JUnit).
No credentials, real patient/donor data, Docker changes, commit/push or Flutter.


Final gate: **136 unit+277 PostgreSQL integration=413 passed**, zero failed/skipped,
172.08 seconds,292 unsuppressed deprecation warnings (290 Alembic configuration
compatibility notices,1 Starlette/httpx,1 AnyIO alias). pip check/Ruff passed in
`python -m yrc.validate`; preflight passed. Fresh base->0008 isolated-schema migration
and existing dedicated database0007->0008 upgrade passed. Legacy upgrade preservation
also exercised by a PostgreSQL regression test. Real Uvicorn probes:live200,ready200,
unauthenticated auth/me401. `python -m compileall -q yrc tests migrations scripts`
and `git diff --check` passed. Migration0001–0006 unchanged; no existing DB was reset.

Commands: `python -m yrc.validate --preflight-only`; focused pytest paths
`tests/unit/test_availability_contracts.py tests/integration/test_volunteer_admin.py
 tests/integration/test_coordination.py tests/integration/test_requests.py` with
`--require-integration -ra`; `python -m alembic upgrade head`;
`python scripts/check_fresh_database.py --isolated-schema`;
`python scripts/http_smoke.py`; `python -m yrc.validate`; compileall;git diff --check.
Full JUnit archived as backend/ci-artifacts/phase3e-complete-results.xml (ignored).
New source:volunteers contracts/router/service/repository, migration0008,availability
unit tests,volunteer integration tests and shared real-upgrade helper. Existing
Principal domain loading and request eligibility extended for membership lifecycle.
API/architecture/checklist/README/design updated. Event allocation/meeting sources
are deliberately added only by their subsequent owning phases, not fabricated.
