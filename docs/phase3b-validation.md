# Phase3B validation — accepted baseline regressions

Current evidence:user-verified successful CI[46365600188](https://github.com/shivam-mk1/yrc_manager/actions/runs/46365600188)
at commit97437f641529cb8e2d361aaadc57674c086823ea includes all Phase3B regressions:
119 unit+240 PostgreSQL integration=359 passed,zero skipped,head0006,HTTP/Ruff/compile passed.
The failed-run and environment records below are historical and preserved,not the current status.
Phase3D–3I changes are separate uncommitted local work,with no new CI claim.

## CI run 46138244987 and terminal-request fixture correction

The user supplied the actual result of [run 46138244987](https://github.com/shivam-mk1/yrc_manager/actions/runs/46138244987)
at commit `aacc213f8dc04f4825f23657a98475a74774c333`:
**191 passed, 3 failed, zero skipped**. Fresh migration through 0004, HTTP smoke
checks, Ruff and Python compilation all passed. The only failures were the three
FULFILLED/CANCELLED/EXPIRED cases of `test_terminal_requests_reject_coordination`.
Their fixture reused `:status` in assignment and comparison contexts, causing
PostgreSQL bind-type inference to fail before the coordination assertions ran.

The test setup now uses a separate boolean `:is_cancelled`, supplied as
`status == "CANCELLED"`. All three parameter cases and their existing assertions
remain intact. No production code, dependencies, migrations (including 0001–0003)
or Phase 3A tests changed.

Local retry: the focused test was attempted first, then the complete suite with
`--require-integration`. Both stopped with exit 4 because YRC_TEST_DATABASE_URL is
unset; no integration case was executed or counted as passed. The fresh Alembic
and HTTP scripts were attempted but stopped on missing SQLAlchemy/pydantic-settings.
Ruff is unavailable. Dependency installation still fails in this session. Python
compilation and the separately runnable **74 unit tests passed**. These local
limitations do not negate the supplied CI results or establish a green replacement run.

A new fully green run is required before Phase 3B is complete or any next increment
begins. Earlier local reports below are historical.

## Baseline and preservation

The working tree was clean and HEAD exactly matched the user-verified baseline
`4a0f9af26ba52603adc012e7d05d82139c071a64` before changes. The user supplied
[Phase 3A run 46135594486](https://github.com/shivam-mk1/yrc_manager/actions/runs/46135594486):
126 passed, zero skipped, migration 0003, HTTP probes, Ruff/compilation passed.
Existing `.gitignore` content and unrelated work are unchanged. Migrations and SQL
0001, 0002 and 0003 were byte-compared against HEAD and remain unchanged. All
existing Phase 3A tests are untouched; migration 0004 is a forward addition only.

## Implemented and reviewed

- Separate current tag lifecycle/generation and immutable original participation origin.
- Active Volunteer/domain target checks, configured manager grants/scope, safe self-join.
- Controlled own transitions, stale-version rejection, removal without loss of work.
- SQL-enforced activation/lifecycle, append-only activity and preserved legacy snapshots.
- Atomic tag/activity/notification/audit writes; serialized duplicate tag requests.
- Recipient-only inbox/unread/read, static text and push NOT_REQUIRED, no external push.
- Request-specific sensitive/feed access; terminal/withdrawn historical rows do not grant it.
- 29 new unit cases and 39 new real PostgreSQL integration cases prepared.

The expanded suite contains **194 cases: 74 unit + 120 integration**. This is an
inventory, not a claim of 194 passed tests.

## Actual local evidence

| Check | Actual result |
| --- | --- |
| Focused transition/contract unit cases | **29 passed** |
| All unit cases | **74 passed** |
| Exploratory full suite | **74 passed, 120 skipped** |
| Required focused PostgreSQL suite | **Blocked**, exit 4; no YRC_TEST_DATABASE_URL |
| Required complete suite, `--require-integration` | **Blocked**, exit 4 |
| Full Alembic fresh-database script | **Blocked**, missing SQLAlchemy/runtime dependencies |
| Real HTTP smoke script | **Blocked**, runtime dependencies unavailable |
| Ruff | **Unavailable**, exit 1; not counted as passed |
| Python compilation / Flake8 / git diff whitespace | Passed |
| Limited offline PostgreSQL SQL checks | Passed, with limitations below |
| New commit / push / exact-SHA CI run | **Not performed**; required local gates have not passed |

Dependencies still cannot be downloaded within this session and no permitted
normal PostgreSQL connection/test URL is available. Installing the manifest was
retried without changing versions or installing globally. No Docker socket access,
privilege escalation or sandbox changes were used. The full gate remains blocking;
no tests were skipped/removed/relaxed to claim success.

Artifacts:

- [Focused unit results](evidence/phase3b-focused-unit.txt)
- [Focused database gate](evidence/phase3b-focused-integration.txt)
- [Required full gate](evidence/phase3b-full-required.txt)
- [Exploratory output with skips explicit](evidence/phase3b-local-tests.txt)
- [Test inventory](evidence/phase3b-inventory.txt)
- [Ruff attempt](evidence/phase3b-ruff.txt)
- [Compilation](evidence/phase3b-compile.txt)
- [Alembic attempt](evidence/phase3b-fresh-alembic.txt)
- [HTTP attempt](evidence/phase3b-http-smoke.txt)
- [Offline PostgreSQL checks](evidence/phase3b-offline-postgresql.txt)

## Limited real PostgreSQL SQL verification

A newly initialized private temporary PostgreSQL 16.15 cluster was used with its
[supported single-user mode](https://www.postgresql.org/docs/16/app-postgres.html#APP-POSTGRES-SINGLE-USER),
which does not require a server socket. Only synthetic fixture records were created.
SQL from migrations 0001–0003 was executed, legacy tagged WORKING/WITHDRAWN records
were inserted, then migration 0004 SQL executed. Assertions checked preservation of
origin/status/timestamps, correct legacy tag state/unknown attribution/snapshots,
no invented legacy notifications, tag/ack/work/remove/re-tag/withdraw/rejoin states,
DONE/origin/duplicate rejection, immutable activity and notification read state.
The final output contains LEGACY_UPGRADE_SQL_OK, COORDINATION_SQL_ASSERTIONS_OK and
ALL_SQL_0004_CHECKS_OK with no ERROR/FATAL and exit 0.

This verifies SQL DDL/constraint/backfill behavior only. It **does not** run Alembic,
client authentication, actual HTTP or pytest integration tests, and single-user
mode cannot validate realistic concurrent locking. It is not a replacement for
any required check or a reason to commit before those checks pass.

## CI and operational handoff

The existing PostgreSQL 16 workflow discovers all 194 tests and forbids skipped
execution. It performs a genuinely fresh Alembic upgrade to shared head 0004 and
real Uvicorn HTTP probes, and preserves logs/JUnit. Ruff and compilation now run
separately after successful installation even if testing fails, so failures do not
hide lint evidence. No new service or dependency is required.

With a permitted disposable PostgreSQL database and complete project virtual env:

```bash
cd backend
export YRC_DATABASE_URL='postgresql+psycopg://test_user:test_password@127.0.0.1:5432/yrc_test'
export YRC_TEST_DATABASE_URL="$YRC_DATABASE_URL"
export YRC_ALLOW_TEST_DATABASE=1
export YRC_ENVIRONMENT=test
python -m pytest tests/unit/test_coordination_transitions.py tests/integration/test_coordination.py --require-integration -ra
python -m pytest tests/unit tests/integration --require-integration -ra
# The following script requires a separate, completely fresh disposable database:
python scripts/check_fresh_database.py
python scripts/http_smoke.py
python -m ruff check yrc tests migrations scripts
python -m compileall -q yrc tests migrations scripts
```

Review migration/scope changes, require zero skips and green local gates, then
commit, push and inspect the exact-SHA Actions result. Deployment uses the existing
API/database only; `alembic upgrade head` applies 0004. No notification daemon,
Firebase credential or new external service is needed. Existing OCR/S3 deployment
limitations remain separate. Donor matching, completed donations, goodies, external
push and Flutter remain on hold until Phase 3B is fully green.
