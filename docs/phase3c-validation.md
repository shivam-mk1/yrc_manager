# Phase3C validation — accepted at0006

Subsequent remote acceptance:user-verified commit97437f641529cb8e2d361aaadc57674c086823ea,
[CI46365600188](https://github.com/shivam-mk1/yrc_manager/actions/runs/46365600188),
119 unit+240 integration=359 passed,zero skips,fresh0006,actual HTTP/Ruff/compile passed.
This was the clean baseline for Phase3D;all detailed local evidence below is preserved.
New later increments remain uncommitted and require their own CI after authorized delivery.

## Historical local result — 2026-11-29, after P1/P2 corrections

The original 345-test 0005 run passed, but subsequent PostgreSQL review found two
uncovered defects. That original result alone was insufficient for final acceptance.
Both defects are now fixed and covered permanently. The complete required local
gate passed on the current uncommitted working tree based on HEAD
`6763029343c78cf3eafa603a53e4cb23dd9f41d2`. No staging/commit/push, branch change,
Docker operation or Flutter work occurred. No CI or production deployment is claimed.

| Required check | Actual result |
|---|---|
| Dependency consistency / preflight | pip check and yrc.validate --preflight-only passed |
| Photo uncertainty regressions | 5 PostgreSQL-backed cases passed; zero skipped |
| Photo/donation/integrity modules | 86 passed, zero skipped, including all old cases |
| Complete official gate | **359 passed, 0 failed, 0 errors, 0 skipped**, 142.40 seconds |
| Unit tests | **119 passed**, zero failures/errors/skips |
| PostgreSQL integration | **240 passed**, zero failures/errors/skips |
| Fresh base -> 0006 | Existing fresh-database script passed on initially empty yrc_phase3c_test |
| Applied 0005 -> 0006 | Actual Alembic upgrade passed on yrc_phase3c_validation |
| Rich-history upgrade regressions | Valid prior donations/timestamps unchanged; invalid same-person legacy entry refuses upgrade, remains at 0005 without data rewrites |
| Actual HTTP / Uvicorn | Startup/shutdown passed; live **200**, ready **200**, unauthenticated auth/me **401** |
| Ruff / compilation | Passed; Ruff in official gate, compileall separately |
| Whitespace | git diff --check and intended untracked-file checks passed |
| Immutable migrations | All 10 SQL/wrapper files 0001–0005 byte-identical to task start |
| Compose | Restored to original 127.0.0.1:5432:5432; no remaining diff or staging |
| Sensitive configuration | Dedicated credentials private; root log ignored; no secrets in staged candidates/artifacts |

Both databases use PostgreSQL 16.15 at 127.0.0.1:5433 as yrc_phase3c. Only the two
authorized databases were used. No database was dropped, reset or downgraded.
The validation database's existing 0005 install was preserved and upgraded. The test
database initially had zero user tables; it now retains the separate fresh public
0006 installation, with zero business records. Integration fixtures exclude public
and create/drop only their own random schemas. After the full suite, both databases
are at 0006, have no temporary yrc_* schemas and contain zero people, requests or
donations. Roles/interval rules and other base configuration remain as migrated.

### Root causes and fixes

P1: a fresh reader could observe no photo metadata while the original transaction
was still able to commit. The old exception handler deleted storage on that absence.
Photo attachment now uses an explicit transaction and records whether commit began.
Deletion after a database error requires an acknowledged rollback before any commit
attempt, a non-invalidated connection and no remaining transaction. Commit errors,
rollback errors, invalidated connections and unknown outcomes retain private bytes.
Storage failures before database writes may still remove their unused random key.
No verification SELECT is used as rollback proof. Ownership, format, size, checksum,
private storage, audit and download authorization checks are unchanged.

P2: deriving arranging attribution did not prove that the arranger and donor were
different people. The service now resolves the arranger's users.person_id and compares
it with donor_profiles.person_id inside the transaction before insertion; equality
returns 422 with a SELF-flow instruction. Identity text/contact equality is irrelevant.
0006 adds a separate SQL trigger with the same invariant and SQLSTATE 23514 without
replacing any existing donation/history guards. Existing inconsistent rows block
migration for explicit audited reconciliation rather than silent reclassification.

**Private orphan reconciliation remains an operational limitation.** Unknown outcomes
intentionally retain private objects; no automatic cleaner/worker or orphan-retention
policy is implemented or claimed. An operator must establish transaction completion
and absence of references before removal. A single negative query cannot do that.

### New permanent cases (14 additional integration cases)

- Photo commit failure before visibility: successfully stored bytes, real uncommitted
  attachment, application commit error, separate connection sees no row, original
  transaction commits later, authorized HTTP download verifies stored size/SHA-256.
- Lost acknowledgement after successful commit; object remains readable.
- Three uncertain rollback/invalidation modes retain private, non-public orphans.
- Same-person ARRANGED: standalone and confirmed-match attempts reject atomically,
  preserving prior donations, match state/history, goodies events and audit.
- Explicit own person with no profile rolls back newly created donor profile.
- Different external person and different YRC member remain valid ARRANGED donors.
- SELF cannot select another member's existing profile; own SELF still succeeds.
- Direct SQL same-person ARRANGED insertion is rejected independently of the service.
- Two 0005 upgrade cases preserve valid history or refuse inconsistent legacy data.

An initial focused upgrade test expected SQLAlchemy DBAPIError, while migration
wrappers execute through Psycopg directly. The test expectation was corrected to
Psycopg RaiseException plus exact message/SQLSTATE P0001; its affected case and the
complete modules/gate then passed. No security assertion was removed or weakened.
The first focused failure output remains in phase3c-v6-identity-regressions.log/xml.

### Commands and evidence

From backend/, in the existing project virtual environment with dedicated URLs/test
flags passed privately from root .env into subprocess environment:

```bash
python -m pip check
python -m yrc.validate --preflight-only
python -m pytest tests/integration/test_donation_photos.py -k uncertain --require-integration -ra
python -m pytest tests/integration/test_donation_photos.py tests/integration/test_donations.py tests/integration/test_donation_integrity.py --require-integration -ra
python scripts/check_fresh_database.py
python -m alembic upgrade head
python scripts/http_smoke.py
python -m yrc.validate
python -m compileall -q yrc tests migrations scripts
```

Only the fresh-database command overrides YRC_DATABASE_URL in its process to the
already authorized YRC_TEST_DATABASE_URL (the initially empty test database). Other
commands retain the normal validation URL. No credential was printed or passed as
a command-line argument. The official gate runs pip check, Ruff and all unit plus
integration tests with --require-integration; it does not run the separate migration,
network HTTP or compilation commands, which were all executed above.

Current evidence remains local/ignored:

- `phase3c-validation-run.log` (append-only history; narrow root ignore rule).
- `backend/ci-artifacts/phase3c-v6-acceptance.log` and `backend/validation-results.xml`.
- `backend/ci-artifacts/phase3c-v6-final-results.json`.
- `backend/ci-artifacts/phase3c-v6-photo-race.log/xml` and
  `phase3c-v6-photo-and-donation-tests.log/xml`.
- `backend/ci-artifacts/phase3c-v6-fresh-migration.log`,
  `phase3c-v6-upgrade-0005.log`, `phase3c-v6-http-smoke.log`, `api-startup.log`.
- `backend/ci-artifacts/phase3c-v6-compilation.log` and
  `phase3c-v6-immutable-migrations.json`.

The original **345 passed, zero skipped** evidence is preserved. Original gate,
migration, HTTP logs and JSON summaries are unchanged. Before the normal commands
regenerated their standard output paths, the original JUnit/startup bytes were
archived under `backend/ci-artifacts/phase3c-0005-history/`; its JUnit still contains
exactly 345 passing cases. Historical records below retain their original counts.

The original 233 warnings were not suppressed. The new complete run emitted **251**:
249 Alembic path_separator fallback warnings (more fixtures/upgrade checks), one
Starlette HTTPX-backend deprecation and one AnyIO BlockingPortal alias deprecation.
No dependency or warning-filter change was used to obtain passing results.

There are no unresolved local acceptance blockers for the two findings. Remaining
limitations are the intentional private-orphan retention/reconciliation responsibility,
later authorized CI delivery and separate production provider/retention acceptance.
The original 35-file staging manifest gains only .gitignore and the two 0006 migration
files (38 intended files); Compose, credentials and raw/generated evidence stay out.

---

## Historical original 0005 acceptance record (superseded by review corrections)

# Phase 3C validation — local acceptance passed

## Verified run — 2026-11-29

All requested local acceptance checks passed on the uncommitted main working tree
based on HEAD `6763029343c78cf3eafa603a53e4cb23dd9f41d2`. No application code,
test assertion, dependency range or migration correction was needed during validation.
No commit, push, branch change, Docker operation or Flutter work was performed.
The existing Compose/source changes were preserved. GitHub Actions was not triggered;
this is local acceptance evidence, not a claim of a new green CI run or deployment.

Both SQLAlchemy/Psycopg connections were verified with current_database/current_user:

- PostgreSQL **16.15**, host **127.0.0.1**, port **5433**.
- Application/fresh migration: **yrc_phase3c_validation**, user **yrc_phase3c**.
- Integration: **yrc_phase3c_test**, user **yrc_phase3c**.
- Both databases had zero user tables before validation. No provisioning was repeated.
- Credentials stayed in local configuration/process environment and were not printed.
  Test flags/URLs from root .env were passed to subprocesses because the official
  validator and integration fixtures read test authorization through os.environ.

| Required check | Actual result |
|---|---|
| Preflight | Passed, exit 0 |
| Official python -m yrc.validate | Passed, exit 0; pip check, Ruff and full required pytest suite |
| Unit tests | **119 passed, 0 failed, 0 errors, 0 skipped** |
| Real PostgreSQL integration tests | **226 passed, 0 failed, 0 errors, 0 skipped** |
| Total executed | **345 passed, zero skipped**, 134.72 seconds |
| Earlier Phase 3A/3B regressions | Preserved and passed, including 39 coordination integration cases |
| Fresh Alembic | Confirmed no user tables, upgraded through **0005**, exit 0 |
| Real Uvicorn/HTTP | Startup/shutdown succeeded; live 200, ready 200, unauthenticated auth/me 401 |
| Ruff | All checks passed inside the official gate |
| Python compilation | Passed, exit 0 |
| Migrations 0001–0004 | All eight SQL/wrapper files byte-identical to HEAD |
| Whitespace review | git diff --check passed |
| Post-run cleanup | Test database: zero user tables and zero leftover yrc_* schemas |
| Application business data | Revision 0005; zero people, blood requests and donations |

The full suite used **--require-integration** and JUnit confirms the exact split.
No tests were removed, skipped, weakened or replaced with a database substitute.
Normal Alembic and actual HTTP were executed; earlier raw SQL diagnostics are
historical supplementary evidence only. No production/YRC records or yrc_test
were used. All test data was synthetic.

Commands executed from backend/ using the project virtual environment and the
privately configured, dedicated application/test URLs:

```bash
python -m yrc.validate --preflight-only
python -m yrc.validate
python scripts/check_fresh_database.py
python scripts/http_smoke.py
python -m compileall -q yrc tests migrations scripts
```

The official gate expands to pip check, Ruff and:
`python -m pytest tests/unit tests/integration --require-integration -ra --junitxml=validation-results.xml`.
It does not perform the fresh migration, HTTP smoke or compilation; those repository
commands were run separately. No second full suite was needed because the first
complete run passed without code corrections.

Evidence (local, ignored artifacts except the root untracked log):

- `phase3c-validation-run.log`: credential-redacted connection/command/output evidence.
- `backend/ci-artifacts/phase3c-preflight.log`.
- `backend/ci-artifacts/phase3c-acceptance.log`: complete official gate output.
- `backend/validation-results.xml`: full-suite JUnit, 345 cases, zero skips.
- `backend/ci-artifacts/phase3c-test-counts.json`: classified JUnit counts.
- `backend/ci-artifacts/phase3c-fresh-migration.log`.
- `backend/ci-artifacts/phase3c-http-smoke.log`, `backend/ci-artifacts/api-startup.log`.
- `backend/ci-artifacts/phase3c-compilation.log`.
- `backend/ci-artifacts/resolved-dependencies.txt`: exact installed versions.

There are **no remaining local acceptance blockers**. Pytest emitted 233 deprecation
warnings from the Starlette/httpx/AnyIO test stack and Alembic path_separator fallback;
none failed a check and no dependency/configuration changes were made to suppress them.
A GitHub Actions run requires later authorized delivery. Production S3/Tesseract
acceptance, retention decisions, actual medical clearance and external delivery
remain outside this local acceptance result. Flutter remains on hold.

## Historical blocked validation record — 2026-11-28

The following earlier results are retained as history and are superseded by the
verified local run above. Their blocked statuses are not the current result.


Date: 2026-11-28. Branch: main. Starting HEAD:
`6763029343c78cf3eafa603a53e4cb23dd9f41d2` (clean working tree before this phase).
No commit/push was requested or performed. The current source is uncommitted.

## Baseline evidence

Phase 3A: commit `4a0f9af26ba52603adc012e7d05d82139c071a64`,
[run 46135594486](https://github.com/shivam-mk1/yrc_manager/actions/runs/46135594486),
126 passed, zero skipped, fresh PostgreSQL 16 migration through 0003, HTTP health
checks, Ruff and compilation passed (user-supplied verified evidence).

Phase 3B: local HEAD contains the terminal-request fixture correction after
[run 46138244987](https://github.com/shivam-mk1/yrc_manager/actions/runs/46138244987)
at aacc213: 191 passed, 3 failed, zero skipped; migration/HTTP/Ruff/compile passed.
GitHub remote access fails DNS in this environment; a passing replacement run for
6763029 could not be verified. This document does not upgrade that earlier CI result
to passed. Existing Phase 3B evidence remains in phase3b-validation.md.

All eight migration SQL/wrapper files 0001–0004, .gitignore and every pre-existing
integration test were checked against HEAD and are unchanged. No requirement was
removed to make checks pass. No production database or actual donor/patient data
was used. No Docker socket, elevated privileges or sandbox changes were used.

## Actual results

| Check | Actual result |
|---|---|
| Unit suite | **119 passed, 0 failed, 0 skipped**; includes 45 new Phase 3C cases |
| Collection only | **345 collected**: 119 unit, 226 integration; collection is not execution |
| New integration coverage | 106 cases implemented in addition to the preserved 120 existing cases; none executed locally |
| Required full pytest gate | Exit 4 before collection/execution: `Integration gate requires YRC_TEST_DATABASE_URL` |
| Fresh raw PostgreSQL SQL | SQL migrations 0001–0005 accepted on a fresh private PostgreSQL 16.15 single-user cluster |
| SQL workflow assertions | PHASE3C_SQL_ASSERTIONS_OK: atomic completion/deferred guards, snapshots, goodies correction/attribution, duplicate matches, wrong photo type, immutability |
| Legacy SQL upgrade | 0004 synthetic data -> 0005: PHASE3C_LEGACY_UPGRADE_OK; original donation values/timestamps preserved, only known request domains derived, unknown ownership remains NULL |
| Normal fresh Alembic command | Blocked: SQLAlchemy missing; no successful Alembic execution through 0005 claimed |
| Isolated normal PostgreSQL startup | Own temporary cluster only, start failed: `FATAL: could not create any Unix-domain sockets` |
| Actual Uvicorn startup attempt | Exited before startup: `ModuleNotFoundError: No module named 'sqlalchemy'` |
| HTTP smoke script | Blocked on missing pydantic_settings (with PYTHONPATH set); no health/endpoint responses obtained |
| Ruff | Exit 1: `No module named ruff`; not passed |
| Supplementary Flake8 E501/F | Passed for new modules/tests/migration/helper; does not replace Ruff |
| compileall | Passed for yrc, tests, migrations and scripts |
| git diff --check | Passed |
| GitHub Actions | No Phase 3C run; no push authorized |

**Phase 3C is not complete.** There is no full-suite pass or claim of zero skipped
PostgreSQL integration tests. The integration gate failed before execution, rather
than running a permissive suite and counting skipped database cases as successes.
The socket-free SQL diagnostics use genuine PostgreSQL but do not verify SQLAlchemy,
Alembic, ASGI/HTTP, session authorization, concurrent services or photo API behavior.
Those remain pending normal integration execution.

## Reproducible commands executed

Repository root, existing project-specific `.venv` (Python 3.12.3):

```bash
git status --short
git branch --show-current
git rev-parse HEAD
git log -5 --oneline
git ls-remote origin refs/heads/main
.venv/bin/python -m pip list
env PIP_RETRIES=0 PIP_TIMEOUT=5 .venv/bin/python -m pip install -e './backend[test]'
.venv/bin/python -m pip install --no-index --find-links=/tmp/yrc-wheels -e './backend[test]'
.venv/bin/python -m pip install --no-index --find-links=/tmp/yrc-wheels 'pillow>=10.4,<13'
env PYTHONPATH=backend .venv/bin/python -m yrc.validate --preflight-only
.venv/bin/python -m pytest backend/tests/unit -ra --junitxml=backend/ci-artifacts/phase3c-unit-results.xml
.venv/bin/python -m pytest backend/tests/unit backend/tests/integration --collect-only -q
.venv/bin/python backend/scripts/check_phase3c_sql.py
env PYTHONPATH=backend .venv/bin/python -m uvicorn yrc.main:create_app --factory --host 127.0.0.1 --port 8019
.venv/bin/python -m ruff check backend/yrc backend/tests backend/migrations backend/scripts
.venv/bin/python -m compileall -q backend/yrc backend/tests backend/migrations backend/scripts
.venv/bin/python -m flake8 backend/yrc/modules/donors backend/yrc/modules/donations backend/tests/integration/donation_support.py backend/tests/integration/test_donor* backend/tests/integration/test_donation* backend/tests/unit/test_donation_contracts.py backend/migrations/versions/0005_donors_donations.py backend/scripts/check_phase3c_sql.py --max-line-length=100 --select=E501,F
git diff --check
git diff --stat
```

From backend/:

```bash
../.venv/bin/python -m pytest tests/unit tests/integration --require-integration -ra
../.venv/bin/python scripts/check_fresh_database.py
env PYTHONPATH=. ../.venv/bin/python scripts/http_smoke.py
```

The SQL helper always initializes its own temporary cluster and cannot target an
existing database. It runs initdb and postgres --single -j, validates error output
and sentinels, and removes its cluster. It is an optional diagnostic, not a substitute
CI gate. Synthetic SQL/legacy logs are in `backend/ci-artifacts/phase3c-offline/`;
unit JUnit evidence is `backend/ci-artifacts/phase3c-unit-results.xml`. Artifacts and
local virtual environment remain ignored. Initial direct single-user diagnostics
also logged to `/tmp/yrc-3c-sql-m14ecawt/`. A subsequent isolated pg_ctl start used
that cluster's own socket directory and failed; no existing server was targeted.

## Coverage added

- Unit: mandatory identity normalization/student roll rules, attribution spoofing,
  future dates/units/association contracts, match matrix, override contract,
  calendar month-end/leap/year rollover and dynamic tracking/medical disclaimer.
- Donors: create/validation, account person reuse, ambiguity conflicts, masked
  directory/contact lookup scope, pagination/search, update/deactivation/snapshots.
- Matches: explicit grants/revocation, domain scope, actor spoofing, all supported
  transitions/stale versions, separate immutable history, duplicate/race behavior,
  request-specific active participation without directory escalation, completion
  mismatch/duplicate/rollback and standalone DONATED rejection.
- Donations: session-derived SELF/profile creation, ARRANGED without donor.manage,
  complete snapshots, explicit reuse/conflicts, configurable/missing interval rules,
  history/privacy, future/retry guards, direct SQL invariant and immutability tests.
- Photos: PNG/JPEG, MIME/signature/malformed/path/size/pixel/decompression rejection,
  recorder/manager authorization, no OCR, private verified metadata, hash/size/missing
  object handling, partial storage failure and attachment rollback cleanup.
- Goodies: exact default role grants, queue counts/filtering/privacy/domain scope,
  duplicate/concurrent provision, reason/versioned admin reset, immutable previous
  attribution, provision/override audit failure rollback.
- Migration: fresh head fixture, SQL-layer workflow/deferred checks, legacy 0004
  upgrade preserving snapshots/timestamps and unknown ownership.

## Remaining validation and deployment requirements

The package resolver cannot obtain the declared build/runtime/test packages.
Missing preflight packages: compatible setuptools, SQLAlchemy 2.0.x, Alembic,
pwdlib/Argon2, pydantic-settings, pypdf and Ruff. Pillow 12.3.0 was installed into
`.venv` from an already available wheel within the unchanged declared range; no
global installs or unsupported SQLAlchemy 2.1 fallback were used. No dependency
manifest or version range was changed. A complete compatible offline wheelhouse
or working package-index access is needed.

Provide a disposable PostgreSQL 16 database in an environment permitting database
connections; configure YRC_TEST_DATABASE_URL and YRC_ALLOW_TEST_DATABASE=1. The
normal fresh/HTTP scripts additionally require YRC_ENVIRONMENT=test and a matching
YRC_DATABASE_URL. Use the existing README/CI procedure and rerun the full required
gate with zero skips, fresh Alembic migration through 0005, real HTTP and Ruff.
Existing GitHub Actions already performs these steps and uploads JUnit/resolved
dependencies/startup/migration/test logs; no additional infrastructure is needed.
No CI run is created without the user's later commit/push instruction.

Migration reconciliation: duplicate active request/donor pairs, duplicate match
completions/photos, impossible prior match/donation links or wrong SELF person
stop migration. Reconcile through an approved audited data correction; do not
truncate tables or invent past donors/actors. Unknown legacy standalone domains
remain NULL and are excluded from Domain Lead routine handover until a separately
reviewed reconciliation exists. Migration downgrade is forward correction or
verified recovery, consistent with previous migrations.

Deploy using private storage/least-privilege runtime identity separate from the
migration owner. Do not grant runtime permission to disable triggers. Operators
must reconcile private orphans only after database recovery confirms no reference;
unknown commit outcome never justifies deleting a potentially referenced object.
S3/Tesseract production acceptance, retention policy, actual donation/medical
clearance and actual goodies handover are not established by these adapters/APIs.
External delivery and Flutter remain out of scope and unimplemented.

## Files in this handoff

Created:

- `backend/migrations/sql/0005_donors_donations.sql`
- `backend/migrations/versions/0005_donors_donations.py`
- `backend/scripts/check_phase3c_sql.py`
- `backend/tests/integration/donation_support.py`
- `backend/tests/integration/phase3c_assertions.sql`
- `backend/tests/integration/phase3c_legacy.sql`
- `backend/tests/integration/test_donation_integrity.py`
- `backend/tests/integration/test_donation_photos.py`
- `backend/tests/integration/test_donations.py`
- `backend/tests/integration/test_donor_matches.py`
- `backend/tests/integration/test_donors.py`
- `backend/tests/unit/test_donation_contracts.py`
- `backend/yrc/modules/donations/__init__.py`
- `backend/yrc/modules/donations/contracts.py`
- `backend/yrc/modules/donations/goodies.py`
- `backend/yrc/modules/donations/match_contracts.py`
- `backend/yrc/modules/donations/matching.py`
- `backend/yrc/modules/donations/photos.py`
- `backend/yrc/modules/donations/router.py`
- `backend/yrc/modules/donations/service.py`
- `backend/yrc/modules/donors/__init__.py`
- `backend/yrc/modules/donors/contracts.py`
- `backend/yrc/modules/donors/intervals.py`
- `backend/yrc/modules/donors/policy.py`
- `backend/yrc/modules/donors/repository.py`
- `backend/yrc/modules/donors/router.py`
- `backend/yrc/modules/donors/service.py`
- `docs/phase3c-design.md`
- `docs/phase3c-validation.md`

Modified:

- `README.md`
- `backend/yrc/core/db.py`
- `backend/yrc/main.py`
- `docs/api.md`
- `docs/architecture.md`
- `docs/checklist.md`

The workflow and dependency manifest are unchanged; existing steps discover all new tests and migrate to SCHEMA_REVISION 0005. No permission seeds/grants change.
