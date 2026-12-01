# Phase 3I validation — local acceptance passed

The prerequisite Phase 3H gate passed 163 unit + 363 PostgreSQL integration = 526
cases, zero skips, at head0012. Phase3I was designed before implementation, preserving
all prior migrations. No commit,push,staging,branch change,Docker or Flutter operation
occurred. Remote CI for this working tree remains pending authorized delivery.

## Actual final results — 2026-11-30

| Required check | Executed result |
|---|---|
| Dependency installation | Existing .venv;editable backend[test,backup] installed;cryptography50.0.2 |
| pip check / preflight | Passed;preflight does not itself claim connectivity |
| Focused new tests | 43 passed,0 failed/errors/skipped,32.19s |
| Complete official gate | **569 passed,0 failed/errors/skipped**,309.12s |
| Unit suite | **174 passed**,0 skipped |
| PostgreSQL integration suite | **395 passed**,0 skipped;--require-integration enforced |
| Fresh Alembic | base->0013 on a fresh random schema in dedicated validation DB;existing tables preserved |
| Existing validation DB upgrade | actual public0012->0013 passed through Alembic |
| Legacy upgrade regression | real0012->head preserves unknown legacy backup metadata without fake verification |
| Actual API smoke | Uvicorn,live200,ready200,unauthenticated auth/me401 |
| Actual backup | PostgreSQL16.15 pg_dump;AES256-GCM private upload/download/hash/decrypt verification |
| Actual staging restore | pg_restore into new isolated schema in separate dedicated DB;revision0013 and actual HTTP200/200/401 |
| Ruff | Passed in official gate and final explicit review |
| Compilation | python -m compileall -q yrc tests migrations scripts passed |
| Whitespace | git diff --check passed |
| Immutable baseline | All12 SQL/Python files0001–0006 SHA256-identical to accepted HEAD |
| Repository hygiene | Compose unchanged;configured local credentials absent from versionable files/raw logs;artifacts ignored |

PostgreSQL16.15 at127.0.0.1:5433 used only yrc_phase3c_validation/yrc_phase3c_test with
the privately configured dedicated role. No existing yrc_test,AgentCloud DB,container,
server configuration or unrelated schema was altered. Tests create/drop only their own
random synthetic schemas;staging refuses pre-existing objects. The local fresh check
is accurately an empty-schema migration,not a claim that the whole populated database
was empty. CI retains the strict whole-fresh-database command against temporary PG16.

The complete suite includes all Phase3A,3B and3C tests. Three historical setup DELETEs
became membership deactivation in3E,with assertions unchanged. The0006 upgrade regression
is explicitly pinned to0006 rather than evolving head. No tests/assertions were removed,
weakened,skipped or replaced with SQLite/mocks.

## Failures found and corrected before acceptance

Initial focused runs exposed a malformed shared-authority SQL identifier and PostgreSQL
GROUP BY handling for a constant acknowledgement category. Both corrected with actual
PG regressions. Restore integration then exposed missing schema creation when using
pg_restore schema filtering,and dropped URL session options in the application engine.
Only absent fixed validated staging schemas are now created;existing objects still
refuse restore. Connection options preserve scoped search_path plus mandatory statement
timeout. Real pg_dump/restore/Uvicorn tests cover these corrections.

A direct SQL regression found baseline audit logs blocked UPDATE/DELETE but not TRUNCATE;
new unapplied0013 received its own TRUNCATE trigger before the dedicated DB upgrade.
No applied migration was rewritten. Test-only OpenAPI path and missing UUID import were
corrected while keeping assertions. Failed focused-run logs/JUnit remain preserved as
historical evidence;they are not reported as passed.

## Added coverage

11 unit cases:streamed encryption/nonces/private modes,authentication failure for
wrong key/header/body/tag/truncation,strict recovery contracts/no command or actor
spoofing,safe config representations,audit projection,private bounded storage and
preservation of scoped connection options with mandatory timeout.

32 real PostgreSQL cases:report aggregates/scopes/date validation/contact minimization,
bounded CSV/audit atomicity,filtered audit cursor/safe projection,immutable audit,
uncertain in-flight file inventory retention,symlink safety,backup permissions/dedupe,
concurrent claims/fencing/lease recovery,retry/failure,safe tool/storage errors,uncertain
success acknowledgement without object deletion,real encryption and pg_dump/staged
restore,distinct/revoked approval,SQL bypass prevention,immutable histories,transaction
rollback,concurrent decisions,durable schedules,retention with active-restore protection,
committed retirement before deletion,checksum tampering,expired restore blocking,
fixed-target advisory lock,legacy upgrade,nonempty staging refusal and OpenAPI contracts.
Test adapters inject only deterministic failures;successful backup/restore use actual
PostgreSQL tools/private storage/encryption/application HTTP,not mocked success.

## Commands and retained evidence

Commands ran from backend/ in the existing virtualenv under privately loaded test env:

```text
python -m pip install -e '.[test,backup]'
python -m yrc.validate --preflight-only
python -m pytest tests/unit/test_recovery_primitives.py tests/integration/test_recovery_operations.py tests/integration/test_operational_reporting.py tests/integration/test_restore_tools.py --require-integration -ra --junitxml=ci-artifacts/phase3i-focused-reviewed.xml
python scripts/check_fresh_database.py --isolated-schema
python /tmp/yrc_phase3i_upgrade.py
python scripts/http_smoke.py
python -m yrc.validate
python -m compileall -q yrc tests migrations scripts
```

The temporary upgrade wrapper verified the dedicated DB was0012,ran actual
Alembic command.upgrade(cfg,'head') through its configured connection,and asserted0013;
it never dropped/reprovisioned the DB. The complete official command executed pip check,
Ruff and `pytest tests/unit tests/integration --require-integration -ra
--junitxml=validation-results.xml`. Final root checks:`.venv/bin/ruff check backend`,
`git diff --check`,baseline/secret/ignore checks. Local orchestration redacted configured
URLs/passwords from output without altering test outcomes. Pytest redacts ephemeral
Bearer headers from failure formatting without suppressing assertions/warnings.

Complete log:ignored root phase3c-validation-run.log (append-only historical runs).
Per-command logs:backend/ci-artifacts/phase3c-phase3i-*.log. Focused JUnit:
phase3i-focused-reviewed.xml;full archived JUnit:phase3i-complete-results.xml.
These raw generated artifacts are intentionally excluded from version control.
Curated validation/design/inventory/runbook documents are versionable evidence.

428 warnings remained visible:426 Alembic path_separator compatibility notices,
1 Starlette/httpx transition,1 AnyIO BlockingPortal alias. No warning filter was added.
A pip cache ownership warning simply disabled caching;pip check succeeded. Compatibility
warnings need a reviewed future dependency/configuration change,not suppression.

## Deployment boundaries

Migration0013 and the local tests validate the backend workflow,not a production
restore or secure offsite service deployment. Tests use synthetic dedicated credentials;
production source-read-only/metadata-executor/staging-owner ACLs remain deployment
acceptance. Actual local encryption and staging were verified,but live private S3,
external FCM,Tesseract,key escrow,offsite recovery and production cutover were not.
Production requires separate credentials/storage/key custody and an operator drill.

Uncertain private objects are intentionally retained. Reconciliation inventory is
bounded dry-run only and never deletes on negative queries. Manual deletion requires
an independently proven write fence,transaction resolution and explicit operator
confirmation. No automatic orphan cleanup or production destructive restore is claimed.
See backup-recovery-runbook.md. CI adds a separate database on the same temporary PG16
service and ensures16-client tools;its execution awaits later authorized commit/push.

## Final backend acceptance follow-up — 2026-12-01

The0013/569-test results above remain historical evidence. The current public-media
extension has one migration head0015;its final acceptance follow-up is recorded in
cloudinary-validation.md. Direct connections confirmed PostgreSQL16.15 and the existing
dedicated role/databases. Strict whole-empty-database migration remains BLOCKED because
the role lacks CREATEDB,the disposable database is absent,and an authorized host-terminal
administrator must create it. No existing database was replaced or used as an empty-DB
substitute. Existing0015 Uvicorn/HTTP200/200/401 passed again;startup against a new empty
database remains blocked along with that migration gate.

Live Cloudinary checks are also BLOCKED:public media is disabled and all three credential
fields are empty. The external test adapter is not live-provider evidence. Operations
documentation contains private configuration and exact administrator commands,including
safe cleanup only for the disposable database created for that acceptance run. No live
remote assets were created or deleted. The complete unit/real-PostgreSQL regression
rerun is recorded in the Cloudinary follow-up without replacing prior evidence.

That rerun completed:203 unit+457 PostgreSQL integration=660 passed,zero failures,
errors or skips,368.24s. pip check/preflight,Ruff,compilation,OpenAPI/upgrade regressions
and whitespace passed. All496 known warnings remain visible. Final backend acceptance
is still pending the whole-empty-DB/live-Cloudinary gates above. Raw log label:
phase3c-acceptance-complete.log;separate JUnit:cloudinary-acceptance-followup-results.xml,
both under ignored backend/ci-artifacts. No new remote CI result is claimed.

2026-12-02IST update:the operator provisioned the separate empty database
yrc_cloudinary_fresh_validation. The documented strict whole-database acceptance now
PASSED:actual base->0015 migrations,66 tables,427 validated constraints,182 valid
indexes,154 enabled user triggers,real Uvicorn HTTP200/200/401 and clean shutdown.
All158 CHECKs and149 foreign keys were checked with zero data violations. This
supersedes only the whole-empty-DB/startup blocker above. The application role still
lacks CREATEDB/superuser,no existing database was modified,and the migrated fresh
database is retained. Full evidence and current acceptance status are in the dated
cloudinary-validation.md follow-up and ignored
backend/ci-artifacts/whole-database-20261201T201249Z/. Live Cloudinary remains BLOCKED
by missing credentials;no live provider calls or new remote CI run occurred.

Later2026-12-02IST live follow-up supersedes that missing-credential blocker:actual
configured Cloudinary SDK ping,JPEG/PNG/PDF HTTP workflows,ordered two-page200DPI PNG
delivery,PostgreSQL/request links,donor replacement and controlled transaction safety
passed. All13 run images were publicly fetched and resource-API verified;all13 exact
destroy responses were ok with subsequent NotFound. Run-owned schema removed and
public0015 preserved. Full live evidence and the post-live regression result are in
cloudinary-validation.md and ignored
backend/ci-artifacts/live-cloudinary-20261201T202333Z/. No normal validation database
connection,credential/source/migration change,commit,push or remote CI run occurred.

Post-live official gate:203 unit+457 PostgreSQL=660 passed,zero failures/errors/skips,
368.47s,496 unsuppressed warnings. pip/preflight,Ruff,compilation and whitespace passed;
final public0015 counts/definitions/data counts and Git/credentials preservation passed.
The synthetic local end-to-end Cloudinary acceptance is now PASSED,with production
operational boundaries and future remote CI kept separate in cloudinary-validation.md.
