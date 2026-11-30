# Phase3G validation

Prerequisite local Phase3F:142 unit+304 integration=446 passed,zero skipped,head0009.
Phase3G acceptance in progress. First focused run20 passed;second expanded run24
passed,zero failures/skips. Final expanded run includes SQL snapshot/correction guards.
No accepted existing migration has been rewritten;0010 remains the new forward change.
No commit,push,Docker or Flutter work. No live provider or actual attendance claims.
Raw evidence remains ignored under backend/ci-artifacts/phase3c-phase3g-* and JUnit.


Review found a permission gap after the initial full run:revoking attendance.view_own
blocked current attendance but not its protected history. A permanent PostgreSQL
regression failed with200 instead of403. The history service now requires the same
explicit own-view grant. The failing assertion revealed a synthetic,now-destroyed
session token in pytest's argument rendering;retained logs were redacted without
altering outcomes,assertion formatting was corrected,and a report hook now redacts
Bearer secrets while preserving failures and traces. A unit regression verifies this.
The initial full run472 passed/zero skips (342 warnings,223.18s) is preserved as
phase3g-before-review-results.xml,not final acceptance. A new complete gate is required.


The permission-corrected full gate474 passed,zero skips (343 warnings,223.35s),
preserved as phase3g-before-sql-review-results.xml. Further direct-SQL review reproduced
five failures:nullable decision reason,missing interval end,wrong obligation snapshot,
out-of-target recipient,and attendance-bearing rescheduling. These new regressions
all failed before the fix;the earlier green suites therefore did not constitute final
acceptance. Forward0011 adds DB constraints/triggers;applied0010 is preserved.
New upgrade tests cover valid history preservation and refusal of inconsistent0010
reason data without silently editing it. Final acceptance is pending renewed full gate.


## Final renewed acceptance at0011 (2026-11-30)

**150 unit+331 PostgreSQL integration=481 passed**,zero failed/skipped,230.66seconds.
354 unsuppressed warnings:352 Alembic path-separator compatibility notices,1 Starlette/
httpx transition,1 AnyIO alias. Focused SQL/permission/history suite35 passed,zero skips.
pip check/Ruff passed. Fresh base->0011 isolated schema passed;dedicated validation
DB0009->0010 then0010->0011 actual Alembic upgrades passed. Tests also validate valid
0010 upgrade and transactional refusal of invalid reason data without deleting history.
Actual Uvicorn/live200/ready200/unauth auth-me401 passed after both corrections.
Compilation and git diff --check passed. New0011 is forward-only;0001–0010 preserved.

Commands:preflight `python -m yrc.validate --preflight-only`;focused pytest
`tests/integration/test_meeting_operations.py tests/unit/test_meeting_contracts.py
 tests/unit/test_test_output_privacy.py --require-integration -ra`;
`python -m alembic upgrade head`;`python scripts/check_fresh_database.py --isolated-schema`;
`python scripts/http_smoke.py`;`python -m yrc.validate`;
`python -m compileall -q yrc tests migrations scripts`;`git diff --check`.
Full JUnit archived as phase3g-complete-results.xml. Earlier preliminary results and
failed regressions remain recorded;Bearer values only were redacted from retained
failure logs,without changing outcomes. No external delivery/production deployment
claim. No commit,push,branch changes or Flutter.

Files:meetings contracts/router/service/repository;0010/0011 SQL and Alembic wrappers;
meeting unit/PostgreSQL regressions;test output redaction/unit regression. Modified:
notification snapshot fanout,main routes,readiness revision,own assignment source,
README/API/architecture/checklist/design and validation evidence.
