# Cloudinary public media validation

Latest status,2026-12-02 IST: **whole-empty-database acceptance and live Cloudinary
workflows PASSED**. Real JPEG/PNG and two-page PDF HTTP workflows,public HTTPS delivery,
donor replacement,controlled transaction faults and confirmed13/13-asset cleanup ran
against the configured Cloudinary account and an owned disposable schema inside
`yrc_cloudinary_fresh_validation`. The post-live full regression gate is recorded in
the final dated section below. Earlier BLOCKED entries remain historical evidence;
the dated2026-12-02 results supersede them. No new remote CI result is claimed.

Initial checkout:main at97437f641529cb8e2d361aaadc57674c086823ea,with the existing
124-file Phase3D–3I working tree and actual Alembic head0013. That existing work was
preserved. During validation a concurrent external commit b731b0d(phase3d to3i)
recorded that prior work. Cloudinary edits remain local/uncommitted;this task did not
commit,push,reset,change branches,start Docker or implement Flutter.

The prior569-test0013 acceptance and older359-test Phase3C CI evidence remain valid
historical records. Migrations0014/0015 are new;0001–0013 are preserved. Applied0014 was not rewritten.

## Evidence before final gate

Declared dependencies installed successfully in existing .venv:Cloudinary1.47.0,
PyMuPDF1.28.2,with no global installs. pip check/preflight passed. New SDK/provider
unit tests use deterministic external-call substitutes;successful image decoding,
PDF rendering,PostgreSQL transactions and application APIs execute real code.

Focused initial55 cases passed. Expanded102(63 new plus39 existing requisition cases)
passed;all five request.create roles also passed public-document creation. Additional
SQL history/logging/frame/resource regressions were added before final acceptance.
A known missing-import/fault-harness context-manager issue caused an intermediate
97passed/2failed run;both setup issues were fixed while retaining assertions.

Fresh base->0014 migration passed on a new isolated schema in the dedicated validation
DB. The actual existing dedicated validation DB upgraded0013->0014 through Alembic.
Real Uvicorn live200/ready200/unauth auth-me401 passed. Legacy-image/PDF upgrade regression
preserves existing request/file IDs and created_at/updated_at;unknown PDF counts remain
NULL,private originals are not published. An initial migration harness error used
exec_driver_sql with raw percent signs;corrected before persistent upgrade to the
existing raw Psycopg driver execution convention. No applied earlier migration changed.

An initial complete gate passed640 tests,zero failed/skipped,360.37s,480 unsuppressed
warnings. This is preliminary,not final acceptance. Final resource review then reproduced
an incorrect503/post-upload check when a rendered PNG exceeded the configured image
limit. A permanent real-PG regression failed as expected,then passed after moving the
size check BEFORE external upload. A complete rerun is required and recorded below.
The original640-case JUnit is preserved as cloudinary-before-output-limit-results.xml.

## Final local results and remaining acceptance gate

Final head0015 suite completed successfully: **203 unit +457 real PostgreSQL integration
=660 passed**, zero failures,errors or skips,360.83s. The official command was
`python -m yrc.validate`;its pip check,Ruff and required integration gate passed.
Separate compilation,HTTP,migration and whitespace checks also passed as detailed below.
Overall acceptance remains pending the strict completely-empty-database check and
required live-provider acceptance;an empty schema in an existing database is not
equivalent to the former,and a substituted provider is not live evidence for the latter.

Preliminary0014 gates(640 and641 cases) are retained but do not represent the final
original-image/configurable-rendering policy. Subsequent0015 runs passed658 and659
cases before the final policy and SDK folder-mode regressions were included. The final
660-case result supersedes them without deleting historical logs/JUnit.

| Check | Actual result |
|---|---|
| Dependencies / preflight | Passed in the project .venv;no global installs |
| Unit suite |203 passed,0 failed,0 skipped |
| PostgreSQL integration suite |457 passed,0 failed,0 skipped |
| Complete suite |660 passed,0 failed/errors/skipped,360.83s |
| Fresh isolated schema |Actual Alembic base->0015 passed;existing DB contents preserved |
| Existing dedicated validation DB upgrade |Actual0013->0014->0015 passed |
| Data-bearing upgrade regressions |0006,0013 and0014 fixtures through current head passed |
| Uvicorn / standard HTTP |Live200,ready200,unauthenticated auth/me401 |
| Actual public-media HTTP workflow |Multipage PDF/request/page and original JPEG/donor workflows passed |
| Ruff / compileall / git diff --check |Passed |
| Strict completely-empty whole database |Blocked locally;not reported as passed |
| Live Cloudinary account |Not configured/tested;external provider substituted only in automated tests |

PostgreSQL reports16.15 and the expected dedicated role/database. The role has
`rolcreatedb=false`. An administrator probe could not run:the sandbox sudo attempt
was restricted,and its explicitly approved read-only retry returned
`sudo: a password is required`. No password was guessed/requested,no database was
dropped or overwritten,and no server/container/security configuration was changed.
The safe host-terminal procedure in cloudinary-operations.md provisions a new empty
database only if absent. Until it runs the strict official fresh-database script,or a
later authorized CI run does so,that required acceptance check remains unverified.

Warnings were preserved:496 pytest warnings comprise494 Alembic path_separator
compatibility notices,one Starlette/httpx transition warning and one AnyIO BlockingPortal
alias warning. PyMuPDF also emits an upstream fitz-import alias notice on stdout;
the explicitly requested `import fitz` is retained. No warnings were suppressed.

Requirement review corrected direct-image normalization:JPEG/PNG are now sent unchanged
and require exact delivered bytes,with original MIME,size and SHA. The SDK sends no
format/incoming transformation. A new0015 extends the public-image metadata CHECK to JPEG
and preserves all0014 PNGs,documents and history. Real upgrade regressions cover0006 and
0013 legacy data through head,and0014 public PNG data through head. No applied migration
was edited to conceal the draft mismatch.

Page count,DPI,pixel and dimension limits are now configurable within documented safety
ceilings. New PDFs cannot fall back to private original storage when public delivery is
disabled. Legacy originals remain stored for operator conversion but HTTP download409.
The old valid PDF/JPEG test explicitly configures its external provider fixture and keeps
its201 assertions;active/encrypted422 assertions are unchanged. Other prior assertions
remain intact. New live credentials cannot trigger automated external uploads:fixtures
and CI explicitly select disabled,and public cases inject only the external test adapter.

Actual dedicated DB0014->0015 and fresh base->0015 isolated schema passed;Uvicorn health
200/200/401 passed. A separate real Uvicorn/Unix HTTP workflow passed public PDF upload,
reviewed request submission,all-page detail/retrieval,donor creation,original JPEG upload
and donor image detail. Only external Cloudinary was injected;HTTP transport,auth,SQL,
PDF/JPEG handling and services are actual. No production mock endpoint was introduced.

## Tests and safety coverage

New tests cover official SDK options/image resource type/random folder IDs/HTTPS URL
validation/deletion/error handling/missing credentials;real fitz multi-page200DPI
rendering,rotation,full media-box edges,white PDF backgrounds/original image alpha preservation,original image metadata preservation,animated
frames,page/pixel/byte limits,encrypted/active/malformed PDFs and direct JPEG/PNG.

PostgreSQL cases exercise ordered pages/source metadata,duplicate and blank identical
pages,one OCR job/document,no original public PDF stored,all-role creation,ownership,
file/document/OCR mismatch,reuse prevention,per-page OCR order/partial failures/conflicts,
manual correction,protected raw text,Cloudinary integrity,donor version/domain/permission
checks,concurrent replacements,deletion after observable commit,durable deletion retry,
immutable attributed history/direct-SQL guards,rollback,partial upload/render failure,
failed cleanup,late server commit and lost rollback acknowledgements. A real in-flight
transaction remains invisible on a separate connection then commits;its images must
remain readable/hash-verified. The legacy private uploader has the same permanent
commit-uncertainty regression. Private donation evidence remains local under public mode.

No previous security assertion was weakened. Current-head backup/restore tests now use
SCHEMA_REVISION instead of a literal0013;historical revision-specific assertions remain
pinned. A shared OCR field validator avoids duplicate extraction/business rules.
Access-query logging tests prevent source filenames/search contacts reaching standard
Uvicorn logs without suppressing method/route/status or deprecation warnings.

## Reproduction and logs

Private test configuration uses existing PostgreSQL16.15 at127.0.0.1:5433 and only the
dedicated yrc_phase3c_validation/yrc_phase3c_test databases. No existing yrc_test or
AgentCloud container/DB/server configuration was changed. Each integration test owns
random synthetic schemas. Local fresh migration is an empty-schema test preserving
other database contents;CI retains strict completely-fresh DB migration on temporary
PostgreSQL16. No integration skip,SQLite or mocked database is accepted.

Commands executed with the existing virtualenv/private environment,from backend/:

```text
python -m pip install -e '.[test,backup]'
python -m yrc.validate --preflight-only
python -m pytest tests/unit/test_public_media.py tests/integration/test_public_media_operations.py tests/integration/test_requests.py --require-integration -ra --junitxml=ci-artifacts/cloudinary-focused-final.xml
python -m pytest tests/integration/test_public_media_operations.py::test_all_explicit_request_creators_can_submit_public_documents --require-integration -ra
python -m pytest tests/integration/test_public_media_operations.py::test_0013_upgrade_preserves_private_requisition_image_and_pdf_links --require-integration -ra
python scripts/check_fresh_database.py --isolated-schema
python /tmp/yrc_cloudinary_upgrade.py
python scripts/http_smoke.py
python -m yrc.validate
python -m pytest tests/integration/test_public_media_operations.py::test_rendered_page_limit_is_enforced_before_any_external_upload --require-integration -ra
python -m yrc.validate
python /tmp/yrc_cloudinary_upgrade15.py
python tests/http_public_media_check.py
python -m compileall -q yrc tests migrations scripts
```

The temporary upgrade wrapper asserted dedicated DB revision0013,ran actual
Alembic command.upgrade(cfg,'head') through its connection,and verified0014;the next wrapper verified0014->0015 similarly. No destructive
reprovisioning occurred. Root checks:Ruff over backend,git diff --check,baseline migration
comparison,configured-secret and ignored-artifact scans. Private orchestration redacts
configured URLs/passwords from evidence without changing test outcomes.

Ignored raw evidence:phase3c-validation-run.log(append-only historical log),
backend/ci-artifacts/phase3c-cloudinary-*.log,cloudinary-focused*.xml and archived complete
JUnit. No raw log/JUnit/.env/.venv/private storage/cache/dump belongs in version control.
Curated design/operations/validation and API/architecture/checklist documents are intended.

Final suite log:backend/ci-artifacts/phase3c-cloudinary-final-complete.log.
Final JUnit:backend/ci-artifacts/cloudinary-complete-results.xml(also the current
backend/validation-results.xml). Separate final-fresh,final-upgrade,final-http,
final-public-http and final-compilation logs record the non-pytest checks.

Live Cloudinary account delivery remains unverified:configure credentials privately and
run the synthetic live-account procedure in cloudinary-operations.md. SDK/network test
substitutes never claim real Cloudinary storage/delivery. Public URLs are intentionally
unauthenticated;other asset categories stay private. Unknown public orphans are retained
until fenced operator reconciliation. Only committed donor-image retirements have a
bounded retry utility. Free-plan quotas and external image backup/retention remain
operator responsibilities;SQL backup alone does not preserve external image bytes.

## Final acceptance follow-up — 2026-12-01

Start of this follow-up:branch main,HEAD
`b731b0d6a092bbe6513cef5c642e130a36040873`,28 modified tracked files,22 untracked
files,empty Git index. A private starting manifest records per-file hashes so existing
implementation and migration preservation can be checked at the end. No staging,
commit,push,branch switch,reset,clean,stash or Flutter work is authorized/performed.

Actual Settings and SQL checks confirmed PostgreSQL
`16.15 (Ubuntu 16.15-0ubuntu0.24.04.1)`,role yrc_phase3c,application database
yrc_phase3c_validation and integration database yrc_phase3c_test. The role still lacks
CREATEDB. Catalog inspection found no database matching yrc_cloudinary_fresh_%;the
proposed disposable name is yrc_cloudinary_fresh_validation. **No disposable database
was created or migrated,and no initial-empty-state success is claimed.** Administrator
access was previously unavailable because sudo required a password;this follow-up did
not retry increasingly privileged commands,guess passwords or alter authentication.
The exact authorized host-terminal creation/migration/HTTP/cleanup procedure is in
cloudinary-operations.md. No application-role privilege grant is required.

Actual Alembic history has one linear chain,base->0001->...->0015,one head0015,and
application SCHEMA_REVISION0015. All30 SQL/Python migration files0001–0015 remain
byte-identical to the beginning of this follow-up. The existing validation DB reports
0015 and normal repository-table SELECTs succeed. Its catalog contains66 public tables,
182 indexes,149 foreign keys and154 user triggers. These existing-DB checks are NOT
proof of a whole-empty-database migration.

Cloudinary configuration is `disabled` and cloud name/API key/API secret are all absent.
Therefore live PNG/JPEG upload,live multipage PDF HTTP ingestion,public HTTPS delivery,
resource-type verification and Cloudinary deletion are **BLOCKED**,not passed through
mocks. No real Cloudinary call,synthetic upload or remote deletion occurred;no live
asset needs cleanup. Privately populate the documented variables before live acceptance;
never paste a secret into chat. The configured rendering DPI is200.

Available checks are being rerun in the existing virtualenv with private configuration.
Actual Uvicorn against the existing0015 validation DB returned live200,ready200 and
unauthenticated auth/me401,then exited successfully. This existing-DB result does not
satisfy the blocked newly-migrated-empty-DB startup requirement. The actual HTTP
public-media regression also passed PDF/request/page and donor/JPEG workflows with
only the external Cloudinary provider substituted;it is explicitly not live evidence.
Compilation and preflight passed. The complete official gate subsequently passed
**203 unit +457 PostgreSQL integration=660 passed,0 failed,0 errors,0 skipped** in
368.24s. JUnit was parsed to verify the counts and separately archived as
backend/ci-artifacts/cloudinary-acceptance-followup-results.xml;the earlier660-case
archive remains intact. pip check and Ruff passed in that gate,and explicit root Ruff,
compilation and git diff --check also passed. Test inventory did not change.

The same496 warnings remain unsuppressed:494 Alembic path_separator compatibility
notices,one Starlette/httpx transition warning and one AnyIO BlockingPortal alias
warning. The fitz alias stdout notice and benign pip-cache ownership warning remain
visible. No new warning category appeared and no warning filter was added.

All62 public-media PostgreSQL cases passed,including partial provider failure,
confirmed rollback,cleanup failure,lost rollback acknowledgement,late server commit,
donor replacement and migration preservation. Their controlled external test adapter
is not a live Cloudinary failure test. Tests use random disposable synthetic schemas;
existing application tables/data are preserved. The actual restore regression stages
only its own isolated schema in the separate dedicated validation database,then removes
that schema;this is not an empty-whole-database migration.

| Required final acceptance status | Result |
|---|---|
| EMPTY DATABASE MIGRATION |BLOCKED:administrator-created disposable database unavailable |
| APPLICATION STARTUP |BLOCKED on required new database;PASSED on existing0015 DB |
| HTTP SMOKE TESTS |BLOCKED on required new database;existing0015 probes200/200/401 PASSED |
| LIVE CLOUDINARY IMAGE UPLOAD |BLOCKED:credentials absent |
| LIVE MULTI-PAGE PDF WORKFLOW |BLOCKED:credentials absent |
| CLOUDINARY PUBLIC DELIVERY |BLOCKED:no live URL retrieved |
| CLOUDINARY CLEANUP |BLOCKED:no live acceptance assets created or deletion verified |
| FULL REGRESSION SUITE |PASSED:660 passed,0 failed/errors/skipped |
| GIT WORKTREE PRESERVATION |PASSED:existing implementation retained;documentation-only follow-up |

Final backend acceptance is **not granted**. No disposable database or live remote
resource was created,so neither has pending cleanup from this follow-up. Only the
temporary HTTP/test processes and their owned synthetic schemas/resources were created;
they shut down/cleaned up successfully. No original PDF was uploaded to Cloudinary.
That last statement records absence of live calls,not a passed live resource-type test.

Commands/log labels,from backend/through the private orchestration wrapper:

```text
python -m alembic history --verbose
python -m yrc.validate --preflight-only
python scripts/http_smoke.py --port 18315 --log-path ci-artifacts/acceptance-0015-api-startup.log
python tests/http_public_media_check.py
python -m yrc.validate
python -m compileall -q yrc tests migrations scripts
git diff --check
```

The existing official gate executes pip check,Ruff and all unit/PostgreSQL tests with
--require-integration,including actual upgrade,OpenAPI,rollback/concurrency and cleanup
regressions. It does not run strict whole-empty-DB validation or live Cloudinary calls.
Raw output is appended to ignored phase3c-validation-run.log and per-command
backend/ci-artifacts/phase3c-acceptance-*.log. No generated image/PDF,log,XML or credential
belongs in version control. Historical successful and intermediate failed evidence is
preserved without rewriting results.

Final Git state for this follow-up:original/final branch main;original/final HEAD
`b731b0d6a092bbe6513cef5c642e130a36040873`. Final status has29 modified tracked
files,22 untracked files and0 staged files. The increase from28 tracked modifications
is the requested update to previously clean docs/phase3i-validation.md. Only Markdown
documentation changed during this follow-up;per-file hashes confirm all prior source,
test,configuration,workflow and migration content was retained. No commit,push,branch
change or staging occurred. Compose is unchanged. Configured credentials are absent
from versionable files and raw evidence;private environment/artifacts remain ignored.
Exact status/diff outputs:backend/ci-artifacts/acceptance-git-status.txt and
acceptance-git-diff-stat.txt. These generated evidence files are excluded from Git.

## Whole-database fresh-install acceptance — 2026-12-02 IST

**EMPTY DATABASE ACCEPTANCE: PASSED.** The operator provisioned the new disposable
`yrc_cloudinary_fresh_validation` database before this run. The documented strict
whole-database procedure in cloudinary-operations.md completed without a migration or
application defect. No source,configuration,test or migration changes were needed.
This supersedes the empty-database/startup/HTTP blockers in the 2026-12-01 table only;
overall live Cloudinary acceptance is still pending credentials and a separate live run.

The existing private backend URL supplied the host127.0.0.1,port5433,role yrc_phase3c
and credentials. Only its database component was changed for the connection. The
documented test flags were applied and public media was disabled. The private .env
was not rewritten. No connection was opened to yrc_phase3c_validation or any other
existing application database. No credential or credential-bearing URL was printed
or retained in validation output;the Alembic current-command URL was redacted.

Before migration,read-only SQL independently confirmed PostgreSQL
`16.15 (Ubuntu 16.15-0ubuntu0.24.04.1)`,owner/application role yrc_phase3c,current schema
public,zero user tables across all non-system schemas,and no public.alembic_version.
The role had CREATEDB=false and superuser=false before and after validation.

The unmodified `scripts/check_fresh_database.py` ran in its strict default mode,
without --isolated-schema. It invoked the real `python -m alembic upgrade head`.
A private logging-only observer preserved every actual upgrade message:
base->0001->0002->0003->0004->0005->0006->0007->0008->0009->0010->0011->0012->0013->0014->0015.
All15 revision transitions matched the inspected linear migration chain. Alembic
history has one head0015;the final database contains exactly one version row,0015,
matching application SCHEMA_REVISION. No stamping,manual schema construction or
previously populated schema was substituted for the complete migration.

| Required validation | Result |
|---|---|
| Whole-empty-database migration |PASSED:actual base->0015,all15 migrations |
| Final Alembic revision |Exactly0015;single head and single version row |
| PostgreSQL tables |66;exact migration-declared table set including alembic_version;all SELECTs succeed |
| Constraints |427 validated:66 primary keys,40 unique,149 foreign keys,158 CHECKs,14 constraint triggers |
| Indexes |182 valid,ready,live;all76 explicitly declared migration indexes present,remaining106 back primary/unique constraints |
| Triggers |154 user triggers;exact migration-declared set including dynamic loops;all enabled |
| Internal FK triggers |596 present and enabled |
| Migration functions / extension |All53 migration-defined functions present;pgcrypto installed |
| Existing seeded data integrity |All158 CHECKs and149 foreign keys queried;zero violations |
| Public-image0015 constraint |verified_public_image_metadata validated;original JPEG/PNG metadata and16000000-pixel limit present |
| Actual FastAPI/Uvicorn startup |PASSED:yrc.main:create_app --factory on127.0.0.1:18316 against the fresh database |
| GET /health/live |200;body status=ok |
| GET /health/ready |200;body status=ready |
| GET /api/v1/auth/me without authentication |401 |
| Clean shutdown |PASSED:application shutdown complete,server process finished,process absent,port closed,smoke script exit0 |
| Target database sessions after shutdown |Zero other sessions |
| Live Cloudinary tests |NOT ATTEMPTED:credentials remain unconfigured |

The actual migration/startup run occurred at2026-12-01T20:14:26–20:14:29UTC
(2026-12-02IST). The unmodified `scripts/http_smoke.py` launched and stopped the
actual Uvicorn process;it used real TCP HTTP and PostgreSQL,without provider calls
or dependency overrides. Read-only integrity checks and a PostgreSQL16.15 schema-only
pg_dump then preserved the final schema. The fresh database is retained for review;
no database was dropped and no privilege was granted.

Complete ignored evidence directory:
`backend/ci-artifacts/whole-database-20261201T201249Z/`.
It contains the private credential-redacting orchestration scripts,starting/final Git
and per-file SHA256 manifests,migration-chain.json,alembic-history.log,
strict-fresh-migration.log,alembic-current.log,database-before.json,
postgresql-catalog.json,postgresql-checks.json,postgresql-data-integrity.json,
fresh-database-schema.sql,pg-dump-schema.log,http-smoke.log,
uvicorn-startup-shutdown.log,result.json,and evidence-sha256.json.
Migration and HTTP command output was also appended to the existing ignored
phase3c-validation-run.log. Historical evidence was retained. Credential scans of
new evidence passed. Raw artifacts and the schema export remain excluded from Git.

Git remains on main at`b731b0d6a092bbe6513cef5c642e130a36040873`,with29 modified
tracked files,22 untracked files and0 staged files. Only five documentation files
changed during this run:cloudinary-validation.md,cloudinary-operations.md,
checklist.md,ci-validation.md and phase3i-validation.md. Before/after file hashes
verify all pre-existing implementation,migrations,tests,configuration and .env bytes
were preserved;the index is unchanged. No stage,commit,push,branch switch,reset,
clean or stash occurred. `git diff --check` passed. The historical660-case regression
suite was not rerun because this task changed only acceptance documentation and ran
the actual missing fresh-install checks;its prior results remain separately dated.

## Final live Cloudinary acceptance — 2026-12-02 IST

The real account is now configured through the existing local Settings mechanism.
`YRC_PUBLIC_MEDIA_BACKEND=cloudinary`;CLOUDINARY_CLOUD_NAME,CLOUDINARY_API_KEY and
CLOUDINARY_API_SECRET were present and valid. Values are withheld. The official SDK
initialized and the authenticated Cloudinary API ping returned status=ok. The local
environment file was ignored,untracked and unchanged throughout this run. No secret,
API key,database password,credential-bearing URL or authentication header was printed
or saved in evidence. Configuration was never rewritten.

The existing credential/role was reused with only the database name changed to
yrc_cloudinary_fresh_validation. Its public schema was independently confirmed at0015
with66 tables before testing. The normal yrc_phase3c_validation database was never a
connection target. Synthetic rows used the repository's existing disposable-schema
integration procedure:an owned random yrc_live_ schema was migrated to0015 in the fresh
acceptance database,and actual PostgreSQL sessions were scoped to it. This temporary
session scope permits safe schema cleanup while preserving append-only histories.
The actual FastAPI factory ran under Uvicorn on127.0.0.1:18317. Its only dependency
override supplied that real scoped PostgreSQL engine;Cloudinary,authentication,RBAC,
domain membership,validation,services and transactions were actual application code.
The existing create_member helper bootstrapped synthetic Volunteer/Domain Lead accounts
with normal permissions/domain membership;both logged in through the actual HTTP API.

Synthetic JPEG and PNG documents were posted to
`POST /api/v1/files/requisition-documents`;both returned201. SDK resource reads confirmed
resource_type=image,type=upload,correct original format/size/dimensions,and the documented
dynamic asset_folder yrc/requisition-pages. Donor uploads used yrc/donor-images.
Every public ID matched the existing purpose prefix plus64 random hex characters.
Each exact ID was checked absent through the resource API before upload. No new
acceptance-specific folder or relaxed identifier rule was introduced. A private ledger
identifies all run assets within the application's supported folders.

Every one of the13 uploaded images,including controlled-fault assets,was fetched with
an unauthenticated real HTTPS GET before any deletion. All returned200 with the correct
image/jpeg or image/png content type,decoded with Pillow,and retained exact input
bytes,size and SHA256. No signed URL or authentication header was used for delivery.
Successful document workflows additionally checked stored SQL metadata,asset/page/OCR
relationships,authenticated document detail and backend content delivery.

The synthetic two-page PDF was generated in memory and uploaded through the actual
HTTP document endpoint. Page1 reads `YRC ACCEPTANCE TEST PAGE ONE`;page2 reads
`YRC ACCEPTANCE TEST PAGE TWO`. Real validation and PyMuPDF rendering produced two
ordered1000x667 PNG images at the configured200DPI. The upload observer recorded
sequential page uploads,and actual Cloudinary resource metadata independently confirmed
both were image/png resources. Publicly delivered bytes matched independent200DPI
reference renders in page order. A retained contact sheet was visually inspected and
confirmed the correct distinct text and red/blue page markers. PostgreSQL page_count=2,
page_numbers=[1,2],source hash/size,asset metadata and one OCR job were verified. Actual
reviewed request creation returned201;request detail retained both pages and the
first-page compatibility anchor. No original PDF was sent to the SDK or persisted in
file_assets. Source/PDF/page processing used memory;no temporary source/render files
were created. The contact sheet is deliberate ignored evidence,not an application
temporary document. No Cloudinary PDF-delivery setting was changed.

An isolated donor was created through the actual API. A JPEG image upload returned201,
then a PNG replacement returned201 with a new version and public URL. SQL confirmed
the active reference,two attributed donor_image_history rows and a durable DELETED
retirement. Immediately before the real destroy call,a separate PostgreSQL connection
observed the committed replacement,history and PENDING retirement. The old image was
therefore deleted only after the replacement commit was visible. Active-image public
delivery and donor-detail URL passed. A Volunteer donor-image write returned403.

Controlled fault coverage used only this run's synthetic data and assets:

- Actual HTTP document upload with a run-owned rejecting audit trigger uploaded two
  real pages,then rolled back. Application compensation deleted both assets with real
  Cloudinary confirmation;document/page/file/OCR counts were unchanged.
- Actual HTTP donor replacement with the same isolated SQL fault rolled back and
  deleted only the new image. The previously committed image remained publicly readable;
  active reference and image history were unchanged.
- Service-level pre-send upload exceptions at pages1 and2 produced503 without any
  successful SQL document. In the page2 case,the acknowledged first real Cloudinary
  image was deleted with confirmation. The injected failing call was never sent to
  Cloudinary;this is controlled failure handling,not evidence of a real provider outage.
- Service-level lost-COMMIT-acknowledgement injection kept actual PostgreSQL transactions
  in flight. A separate connection initially saw no new document/current-image change.
  All live images were retained and publicly readable while the commit was uncertain.
  Actual later server commits succeeded. For the donor,the previous image was retired
  only after that acknowledged late commit. These are real SQL/live-resource safety
  checks with a controlled acknowledgement fault,not an observed network outage.

Cleanup followed a writer fence:Uvicorn stopped gracefully,its thread ended,the port
closed,and no other acceptance-database session or prepared transaction remained.
All deliberately uncertain transactions had been positively resolved. Evidence was
saved before dropping only the recorded run-owned schema through the established
test cleanup procedure. No append-only trigger was disabled to erase records.
Only ledger-owned IDs,each absent before this run,were eligible for remote cleanup.
All13 destroy operations returned result=ok,and the resource API independently
returned NotFound for each. No folder/broad deletion occurred and no pre-existing
asset was deleted. There are zero retained uncertain assets,zero dangling run references
and no remaining run schema. The public schema's original table counts and0015 were
preserved;the acceptance database remains available. CDN invalidation was requested;
global CDN/cache/copy erasure is not claimed.

| Acceptance check | Result |
|---|---|
| Cloudinary credentials loaded |PASSED:actual Settings;values withheld |
| Cloudinary API authentication |PASSED:official SDK ping status=ok |
| Live JPEG upload |PASSED:actual document and donor HTTP workflows |
| Live PNG upload |PASSED:actual document and donor replacement HTTP workflows |
| Public HTTPS delivery |PASSED:13/13 images,unauthenticated200,correct MIME,decode,size,SHA256 |
| Multi-page PDF rendering |PASSED:actual HTTP,two distinct ordered PNG pages,200DPI |
| Cloudinary image-only upload |PASSED:all13 resource API records resource_type=image;no PDF submitted |
| PostgreSQL document/page records |PASSED:metadata,ordering,count,OCR and request links |
| Donor-image upload/replacement |PASSED:actual HTTP,history/version/reference and retirement after commit |
| Transaction safety |PASSED:live-resource rollback and late-commit checks;controlled faults distinguished above |
| Cleanup |PASSED:13/13 result=ok plus resource NotFound;schema removed;no dangling references |
| Regression suite |PASSED:203 unit+457 PostgreSQL=660;zero failures/errors/skips |
| Git worktree preservation |PASSED:only six documentation files changed;implementation,migrations,credentials and index unchanged |

Live execution occurred at2026-12-01T20:29:29–20:30:22UTC(2026-12-02IST).
The separate post-live automated gate uses yrc_phase3c_test for disposable integration
schemas and yrc_cloudinary_fresh_validation for disposable restore staging schemas.
Neither URL points to yrc_phase3c_validation. Its external Cloudinary calls remain
substituted by tests with public media disabled;those automated cases are not the
live-provider evidence above.

The post-live official `python -m yrc.validate` gate passed660 tests with0 failures,
0 errors and0 skips in368.47s(pytest console;JUnit suite time368.439s). Parsed JUnit
independently confirms203 unit+457 PostgreSQL cases,including the provider/PDF,
requisition,donor-image and transaction-safety regressions. pip check,preflight,Ruff,
compilation and git diff --check passed. All496 warnings remain visible:494 Alembic
path_separator notices,one Starlette/httpx transition and one AnyIO BlockingPortal
alias notice. The upstream fitz import notice is retained. No tests or warnings were
weakened,filtered or suppressed. Automated provider substitution is distinct from
the actual live results above.

Final read-only PostgreSQL verification still reports0015,66 public tables,427 validated
constraints,182 valid indexes and154 enabled user triggers. Every public constraint,
index and trigger definition matches the preserved fresh-install catalog exactly.
Original public row counts are unchanged;no run/test schema,other target session or
prepared transaction remains. The role still has CREATEDB=false/superuser=false.

Evidence directory:`backend/ci-artifacts/live-cloudinary-20261201T202333Z/`.
Detailed synthetic URLs and exact public IDs appear only in ignored local evidence.
Key artifacts:configuration-and-ping.json,database-before.json,isolation.json,
live_acceptance.py,live-summary.log,live-application.log,asset-ledger.json,
provider-events.json,live-jpeg-document.json,live-png-document.json,
live-two-page-pdf-document.json,public-delivery-page-order-evidence.png,
donor-workflow.json,database-final-run-records.json and live-result.json.
The logging observer preserved SDK request bytes/options/results and delegated the
actual upload/destroy calls unchanged;its extra read-only metadata/delivery probes and
deletion guards supplied evidence without substituting the provider.

Post-live artifacts also include regression_validation.py,dependency-consistency.log,
preflight.log,full-regression.log,live-followup-regression-results.xml,
regression-result.json,ruff.log,compilation.log,git-diff-check.log,
independent-evidence-checks.json,dependency-versions.json,database-final.json,
worktree-preservation.json,credential-scan.json,the original/final Git status/index/
branch/HEAD and file-SHA256 manifests,and evidence-sha256.json. The previous JUnit
was archived before the gate. The historical phase3c-validation-run.log was appended
without replacing earlier evidence. Logs/schema images/JUnit remain ignored.

Original and final Git state:main at`b731b0d6a092bbe6513cef5c642e130a36040873`,
29 modified tracked files,22 untracked files,0 staged files. The index is byte-identical
by recorded entries. Only README.md,cloudinary-validation.md,cloudinary-operations.md,
checklist.md,ci-validation.md and phase3i-validation.md changed during this run.
All other starting files,including every source/test/configuration file,all30 migration
SQL/Python files and the credentials file,retain their starting SHA256 values. No
stage,commit,push,branch change,reset,clean,stash or Flutter work occurred. Configured
secret/bearer scans of evidence and changed documentation passed without revealing
values. **Local synthetic end-to-end Cloudinary acceptance is PASSED.**

Remaining scope limits:quota exhaustion,actual provider/network outage,live OCR-provider
extraction,global CDN erasure,production deployment/offsite media retention and unknown
orphan reconciliation were not exercised. Controlled exceptions do not claim those
events occurred. These operational boundaries and future exact-SHA remote CI remain
separate from the completed synthetic local live-account workflows.
