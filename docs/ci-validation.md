# Backend CI validation

## Historical Phase3B run — terminal-request test setup failure

User-supplied [run 46138244987](https://github.com/shivam-mk1/yrc_manager/actions/runs/46138244987)
for `aacc213f8dc04f4825f23657a98475a74774c333` finished with **191 passed,
3 failed, zero skipped**. Fresh migration 0004, HTTP smoke checks, Ruff and
compilation passed. Only the three terminal-request parameter cases failed due
to inconsistent PostgreSQL type inference for a repeated fixture bind parameter.

The test-only correction separates the boolean `is_cancelled` from `status` and
keeps all parameter cases/assertions. Production logic, dependencies, migrations
and Phase 3A tests remain unchanged. Local required-test/Alembic/HTTP/Ruff retries
are blocked by the current database/dependency setup; 74 unit tests and compilation
passed. See phase3b-validation.md. No green replacement CI run is claimed; Phase 3B
and subsequent increments remain gated.

## Verified Phase 3A baseline and current Phase 3B gate

The user verified commit `4a0f9af26ba52603adc012e7d05d82139c071a64` and
[run 46135594486](https://github.com/shivam-mk1/yrc_manager/actions/runs/46135594486):
126 passed, zero skipped, fresh PostgreSQL 16 revision 0003, HTTP probes 200,
Ruff and compilation passed. Local HEAD matches this supplied baseline.

Phase 3B adds migration 0004 and new tests discovered by the same workflow. All
existing Phase 3A assertions remain unchanged. The migration checker/readiness
use the shared head constant. JUnit, migration, HTTP and resolved-dependency logs
remain preserved. Ruff/compilation now each run after successful installation even
if the test step fails, improving failure evidence without relaxing any gate.
No new infrastructure or dependencies are required for SQL-only notifications.

Phase 3B CI has not run from this session. See phase3b-validation.md; no next
increment or commit while required local gates are blocked. Older reports below
are historical and superseded by the verified Phase 3A result.


## Successful foundation run

[GitHub Actions run 46131165670](https://github.com/shivam-mk1/yrc_manager/actions/runs/46131165670)
was reported successful by the user: **73 passed, zero skipped** (31 unit, 42
PostgreSQL integration), PostgreSQL 16 migration through 0002, actual Uvicorn
startup, liveness/readiness 200, unauthenticated `/auth/me` 401, Ruff and compilation.
The historical local blocker reports are superseded by that CI evidence.

The current session cannot fetch the run page/API. At Phase 3A start the local
HEAD matched cached origin/main at `ce441824c5c0ee98cc773a3a00d40993feac63a7`.
The run's exact head-SHA comparison remains pending independently accessible metadata.

## Phase 3A gate

The existing `.github/workflows/backend-tests.yml` discovers all tests, so the new
request tests are included without weakening or filtering the suite. The fresh
PostgreSQL 16 service has no persistent volume or production connection. Dependency
installation includes the new Pillow/pypdf requirements from `backend/pyproject.toml`.
The existing migration script follows Alembic head (now 0003), and API readiness
checks the shared supported revision constant. The old test assertion of literal
0002 was updated to that constant. Existing migrations 0001 and 0002 are unchanged.

Integration fixtures now supply real private local storage in a per-test temporary
directory. Deterministic OCR providers exercise success/partial/failure with actual
SQL jobs. CI does not claim to have configured production OCR or S3. Default OCR
is disabled and its explicit failure/manual-entry behavior is tested.

No additional service is required: OCR job durability/leases use PostgreSQL.
The real-engine deployment requires Tesseract 5 + English data and Poppler; it is
explicitly configured and runs separately. No in-memory job runner is used.

The workflow runs fresh migrations, actual HTTP health checks, all unit/integration
cases with `--require-integration`, Ruff and compilation, and saves real logs/JUnit.
Any missing DB configuration or skipped tests fail the required gate.

## Phase 3A run 46134428687 — failed test helper

The user supplied [run 46134428687](https://github.com/shivam-mk1/yrc_manager/actions/runs/46134428687)
for commit `b6f7c6d2f7820cbb1cedd1389678af5fac20a50c`: migration 0003 passed;
both HTTP smoke checks returned 200; **126 tests collected, 125 passed, 1 failed,
zero skipped**. Lint/compile were skipped after the test failure.

The sole failure was `test_active_and_encrypted_pdf_rejected`, whose fixture
used removed `PdfWriter.add_js()` under pypdf 7.2.0. The correction uses
`pypdf.actions.JavaScript` with `writer.add_open_action()` and retains HTTP 422
assertions for active JavaScript and encrypted PDFs. The compatible dependency
range is now `pypdf>=7,<8`, without a downgrade or exact pin. No production upload
validation or workflow success criteria were weakened.

Local focused/full PostgreSQL retries were blocked by the missing test DB setup
and denied socket access; Ruff is unavailable, compileall passed, and 45 local unit
tests passed. These do not establish a green replacement CI run. See
`phase3a-validation.md`. Flutter and Phase 3B remain on hold until a new full run passes.


## Accepted Phase 3C remote baseline

User-verified successful run [46365600188](https://github.com/shivam-mk1/yrc_manager/actions/runs/46365600188)
corresponds to commit `97437f641529cb8e2d361aaadc57674c086823ea`: fresh PostgreSQL16
migration through 0006, 119 unit + 240 integration =359 passed, zero failed/skipped,
actual Uvicorn/HTTP probes, Ruff and compilation passed. Local HEAD/origin main
matched that SHA at the start of Phase 3D. Direct run API metadata was unavailable;
this entry attributes remote results to supplied verified evidence. New local work
has not been committed or submitted to CI.

## Phase3D–3I local gates and pending authorized delivery

Each increment passed before the next began:

| Phase | Head | Unit | PostgreSQL | Total | Failed/skipped |
|---|---|---:|---:|---:|---|
| 3D |0007|130|260|390|0/0|
| 3E |0008|136|277|413|0/0|
| 3F |0009|142|304|446|0/0|
| 3G |0011|150|331|481|0/0|
| 3H |0012|163|363|526|0/0|
| 3I |0013|174|395|569|0/0|

Fresh isolated-schema migration and actual previous-head upgrade,real HTTP200/200/401,
Ruff,compilation and whitespace passed for every increment. The local full gate at0013
ran309.12s with428 unsuppressed warnings. Design/phase-specific validation documents
preserve historical failures and evidence. Migrations0001–0006 remain unchanged.

Workflow installation now includes test,backup extras and PostgreSQL16 client utilities;
it creates a second isolated staging DB on the same temporary PG16 service. Strict
whole-fresh DB migration remains the default CI command. Actual pg_dump/encrypted
storage/staging pg_restore/HTTP tests and previous-head upgrades run in the full suite.
No additional external service/production credential is required. Logs/JUnit/dependency
versions remain uploaded with14-day retention. Missing integration prerequisites or
ANY skipped case fail the gate;no filter weakens tests or hides warnings.

These are local results,not a new remote run. At the start HEAD was the accepted baseline
97437f641529cb8e2d361aaadc57674c086823ea. A concurrent external commit
b731b0d6a092bbe6513cef5c642e130a36040873 later recorded Phase3D–3I;this agent did not
commit,push or change branches. The Cloudinary changes remain local.
A final exact-SHA GitHub Actions URL can only be supplied after later authorized delivery.
Live providers,production offsite backup/ACLs/key escrow and controlled cutover remain
separate deployment acceptance,not implied by the synthetic local/CI workflow.

## Cloudinary extension local evidence — head0015

Final official gate:203 unit+457 real PostgreSQL integration=660 passed,zero
failures/errors/skips,360.83s,496 unsuppressed warnings. pip check,preflight,Ruff,
compilation,actual Uvicorn200/200/401 and the public-media HTTP workflow passed.
Fresh isolated-schema base->0015,actual validation DB0013->0014->0015 and data-bearing
0006/0013/0014 upgrade regressions passed. Migrations0001–0013 remain unchanged.

At the initial check,strict whole-empty-database validation had NOT run locally:the dedicated role lacks
CREATEDB and the read-only administrator probe returned `sudo: a password is required`.
Overall acceptance is pending that check;cloudinary-operations.md provides the safe
authorized host-terminal procedure. CI still uses the strict fresh-database command,
but no new exact-SHA remote run is claimed for the uncommitted extension.

The workflow explicitly disables external public media for ordinary tests and adds a
real Uvicorn public-media HTTP check with only Cloudinary substituted. It requires no
live Cloudinary credentials;live-account acceptance remains separate. Logs/JUnit remain
ignored locally and uploaded as CI artifacts,not source. See cloudinary-validation.md.

2026-12-01 follow-up reran the complete official local gate:203 unit+457 PostgreSQL
=660 passed,zero failures/errors/skips,368.24s,496 unsuppressed warnings. Existing0015
Uvicorn/HTTP200/200/401,external-test-provider HTTP workflow,Ruff,compilation and
whitespace passed. At that time,both required final external checks remained BLOCKED:the fresh
disposable database is absent and Cloudinary credentials are absent. This is not new
remote CI evidence or a live-provider acceptance result. See the final status table in
cloudinary-validation.md;historical logs/JUnit remain preserved.

2026-12-02IST:the operator provisioned yrc_cloudinary_fresh_validation. The documented
strict whole-database script now **PASSED**,running every real migration from base
through0015. PostgreSQL16.15 has66 tables,427 validated constraints,182 valid indexes
and154 enabled user triggers;all158 CHECKs and149 foreign keys have zero data violations.
Actual FastAPI/Uvicorn against that newly migrated database returned200/200/401 and
shut down cleanly. Evidence:backend/ci-artifacts/whole-database-20261201T201249Z/.
The role retains CREATEDB=false/superuser=false,the existing validation database was
not connected to,and the fresh database is retained. This closes the local empty-DB
acceptance blocker. Live Cloudinary remains untested because credentials are absent;
no new remote CI run or full regression rerun is claimed. See cloudinary-validation.md.

2026-12-02IST live follow-up:real Cloudinary SDK ping authenticated. Actual HTTP
JPEG/PNG documents,two-page200DPI PDF->PNG,public unauthenticated HTTPS delivery,
SQL/request links and donor-image replacement passed in an owned isolated schema
inside yrc_cloudinary_fresh_validation. Controlled SQL rollback and lost-commit-ACK
checks used live assets;pre-send provider failure injection is explicitly controlled.
All13 run images were resource-API verified and fetched before deletion;all13 destroy
responses were ok with subsequent resource NotFound. Synthetic schema removed;
public0015 preserved;normal validation DB never connected to. These results supersede
the missing-credential blocker above. Post-live full regression is recorded in the
final live section of cloudinary-validation.md;automated provider substitutes remain
distinct from this live evidence. No new remote CI run is claimed.

Post-live official local regression completed:203 unit+457 PostgreSQL=660 passed,
zero failures/errors/skips,368.47s;all496 warnings retained. Dependency consistency,
preflight,Ruff,compilation and whitespace checks passed. Final acceptance-database
public0015 catalog remains66 tables/427 constraints/182 valid indexes/154 enabled user
triggers,with original definitions and row counts unchanged. The separate live and
automated evidence is preserved in the directory above,including parsed JUnit and
regression-result.json. Local synthetic end-to-end Cloudinary acceptance PASSED;
remote exact-SHA CI remains pending later authorized delivery.
