# Implementation checklist

Status is evidence-based. Unchecked items are not implemented or not yet validated, as stated by each item.

## Phase 1 — analysis
- [x] Inspect repository and ancestor instructions (no AGENTS.md found).
- [x] Read complete supplied SQL and product document; inspect mockup.
- [x] Record technology choices, schema findings and safe ambiguity resolutions.
- [x] Establish phased implementation order.

## Phase 2 — database and security foundation (passed)
- [x] Preserve reference SQL as immutable baseline migration.
- [x] Authentication/domain hardening through migration 0002.
- [x] Validated contracts, transactions, invitations, sessions and login throttling.
- [x] Backend RBAC and administrative escalation protections.
- [x] Bootstrap/development seed and local infrastructure.
- [x] Real PostgreSQL migration/authentication/authorization tests.
- [x] Fresh PostgreSQL 16 migration, real startup and HTTP checks in GitHub Actions.

Evidence supplied by the user: [run 46131165670](https://github.com/shivam-mk1/yrc_manager/actions/runs/46131165670),
**31 unit + 42 integration = 73 passed, zero skipped**; Ruff/compilation passed.
This validates foundation revision 0002, not Phase 3A.

## Phase 3A — blood request backend
- [x] Preserve existing uncommitted .gitignore edit; review foundation/docs/migrations.
- [x] Current baseline matches user-verified commit 4a0f9af26ba52603adc012e7d05d82139c071a64.
- [x] Forward migration 0003: verified slips, OCR leases and request/file integrity.
- [x] Private local storage adapter and configurable optional S3 adapter.
- [x] Bounded signature/MIME/extension/parser-validated requisition upload.
- [x] Durable OCR queue/leases, Tesseract provider and explicit disabled-provider behavior.
- [x] Reviewed/manual request creation with mandatory owned verified slip, immediately OPEN.
- [x] Minimized listings, scoped details/documents/OCR and safe request history.
- [x] Unit/security and real-PostgreSQL integration test implementations.
- [x] API and operations documentation.
- [x] Expanded PostgreSQL suite and fresh migration 0003 pass with zero skipped cases.
- [x] User-verified Phase 3A CI run 46135594486: 126 passed, zero skipped; HTTP/Ruff/compile passed.
- [ ] Configured real OCR/S3 deployment acceptance where those providers are used.

Phase 3A backend validation passed at the supplied commit/run. Live Tesseract and
S3 deployment acceptance remain unchecked and are not implied by adapter tests.

## Phase 3B — request volunteer coordination (regression CI verified through Phase 3C)
- [x] Inspect verified baseline, services, immutable migrations and working tree.
- [x] Record origin/tag/work separation, scope and transition matrix before implementation.
- [x] Forward migration 0004, preserving rows/origin/timestamps and append-only activity.
- [x] Scoped manager tagging, versioned removal, participant listing and manager audit.
- [x] Independent Volunteer self-join, acknowledge/decline, progress, withdrawal/rejoin.
- [x] Request-specific participation access and scoped activity API.
- [x] Transactional safe in-app notifications, own inbox/unread/read endpoints.
- [x] 29 new unit cases and 39 real-PostgreSQL integration cases implemented.
- [x] Offline PostgreSQL 16 DDL/legacy-backfill/state assertions (limited SQL evidence).
- [x] API/architecture/operations and validation documentation.
- [x] Normal fresh Alembic upgrade includes 0004 through head 0005 (2026-11-29 local acceptance).
- [x] Full PostgreSQL suite and real HTTP smoke pass, zero skips (2026-11-29 local acceptance).
- [x] Ruff and compilation pass (2026-11-29 local acceptance).
- [x] Phase3B regression CI verified in accepted Phase3C commit/run46365600188;new work remains uncommitted.

Phase 3B regression validation passed in accepted Phase 3C CI run 46365600188 at
commit 97437f641529cb8e2d361aaadc57674c086823ea, including all 39 coordination
integration cases. No CI run exists yet for the new uncommitted Phase 3D work.
Phase 3C local acceptance is tracked below.
See phase3b-validation.md.

## Phase 3 — operational APIs (increment order)
- [x] Private upload finalization, OCR jobs and manually reviewed blood requests (Phase 3A CI).
- [x] Scoped request views, tagging/removal, independent participation and activity.
- [x] Transactional in-app notifications, optional push adapter, outbox worker/retries (Phase 3D local gate; live FCM unverified).
- [x] Donor matches separately from completed Self/Arranged donations.
- [x] Donor search/history, calendar intervals, optional post-donation photograph.
- [x] Atomic goodies handover and separately authorized audited overrides.
- [x] Volunteer administration and availability; own request/task assignments (Phase3E local gate; event/meeting sources follow their increments).
- [x] Events/camps, registrations, allocations, tasks and reports (Phase3F local gate).
- [x] Meetings, audiences, attendance and absence requests (Phase3G local gate at0011).
- [x] Targeted notices, scheduled notifications and acknowledgement (Phase3H local gate).
- [x] Scoped analytics,audit queries,encrypted backups and isolated authorized recovery workflow (Phase3I local gate).
- [x] OpenAPI contracts and real PostgreSQL integration tests for every backend increment.

## Phase 4 — Flutter
- [ ] Create Flutter application, theme, Riverpod injection and HTTP/session layer.
- [ ] Authentication and five role-specific dashboards/navigation.
- [ ] Upload/OCR review, request list/details and coordination.
- [ ] Directory, matches, donations/history/photos and Goodies Desk.
- [ ] Integrate remaining modules with real APIs; no placeholder controls.
- [ ] Mobile/tablet/desktop accessibility, loading/empty/error/retry/session states.

## Phase 5 — verification
- [x] Mandatory verified slip + manual OCR correction tests. (Backend regression suite;Flutter coverage remains pending.)
- [x] Tag notifications and non-tagged participation tests. (Backend regression suite;Flutter coverage remains pending.)
- [x] Self/Arranged identity, student validation and optional photo tests. (Backend regression suite;Flutter coverage remains pending.)
- [x] Calendar-boundary/unknown interval history tests. (Backend regression suite;Flutter coverage remains pending.)
- [x] Goodies permissions, atomic duplicate protection and oversight tests. (Backend regression suite;Flutter coverage remains pending.)
- [x] Role/domain/field-level authorization and session expiry tests. (Backend regression suite;Flutter coverage remains pending.)
- [ ] Flutter widget and end-to-end critical workflows.

## Phase 6 — operations
- [ ] Complete setup/deployment/provider/retention documentation.
- [ ] Dependency/security review and production identity separation.
- [ ] Backup encryption, restoration drill and recovery evidence.
- [ ] Production acceptance and release checklist completed.


## Phase 3C — donor/match/donation/goodies backend (renewed local acceptance at 0006)
- [x] Inspect clean main at 6763029343c78cf3eafa603a53e4cb23dd9f41d2; preserve existing work.
- [x] Record architecture, privacy, transaction and migration design before implementation.
- [x] Forward-only migration 0005; preserve migrations 0001–0004 and all older tests.
- [x] Paginated donor directory, scoped contacts/history, identity reuse and deactivation.
- [x] Versioned request matches and separate typed append-only match history.
- [x] SELF/ARRANGED recording, immutable identity/interval snapshots and atomic match completion.
- [x] Dynamic calendar-month tracking with explicit nonmedical label.
- [x] Optional recorder-owned private JPEG/PNG attachments, retrieval audit and safe cleanup.
- [x] Permission-specific goodies queue, routine provision and reasoned reset/history.
- [x] 45 new unit and 106 new real PostgreSQL integration cases executed and passed.
- [x] 119 unit tests passed; zero unit skips.
- [x] Fresh SQL 0001–0005, workflow/constraint and legacy-upgrade assertions passed on isolated PostgreSQL 16.
- [x] Python compilation and git diff whitespace checks passed.
- [x] Historical fresh Alembic upgrade through 0005 passed; preserved unchanged.
- [x] Historical 0005 suite: 119 unit + 226 integration = 345 passed, zero skipped; review later found two uncovered defects.
- [x] Actual Uvicorn startup, live/ready 200 and unauthenticated auth/me 401.
- [x] Ruff passes in the official gate; compilation passes separately.
- [x] P1: explicit transaction/commit-attempt tracking; delete only after acknowledged rollback before commit.
- [x] P1: five real PostgreSQL uncertainty regressions, plus existing successful/failure photo cases.
- [x] P2: person-ID check in service, SQL guard in 0006, and atomic same-person rejection.
- [x] P2: preserve different-member/external ARRANGED and existing SELF behavior.
- [x] Preserve applied migrations 0001–0005; 0006 adds a guard without replacing earlier triggers.
- [x] Fresh base -> 0006 in the initially empty test database; existing validation database 0005 -> 0006.
- [x] Rich-history upgrades preserve valid records or safely refuse inconsistent legacy data.
- [x] Renewed full gate: 119 unit + 240 integration = 359 passed, zero failures/errors/skips.
- [x] Actual HTTP live/ready 200 and unauthenticated auth/me 401, Ruff, compilation and whitespace checks.
- [x] Restore original Compose port mapping and narrowly ignore the root raw validation log.
- [x] Original 345-test evidence and 233 warnings preserved; new 251 warnings retained without suppression.
- [ ] Automatic private-orphan deletion remains intentionally unavailable;Phase3I provides dry-run inventory/operator procedure.
- [x] Phase3C received exact-SHA passing CI46365600188;new phases require later authorized delivery.

Historical Phase 3C local gate was followed by accepted commit 97437f641529cb8e2d361aaadc57674c086823ea and successful CI run 46365600188 (359 passed, zero skips). Remaining backend development continues locally; no commit/push or Flutter is authorized.
See phase3c-validation.md for actual commands, blocked attempts and deployment requirements.


## Phase 3D — notification delivery (local acceptance passed)

- [x] Design and migration 0007; baseline migrations 0001–0006 preserved.
- [x] Transactional outbox, fenced leases, retries, expiry recovery and dead letters.
- [x] Recipient-only device endpoints, durable registration limits and token privacy.
- [x] Optional disabled/FCM provider and independent worker; no fake push success.
- [x] 390 tests passed (130 unit/260 PostgreSQL), zero skips; fresh/upgrade0007, HTTP/Ruff/compile/whitespace passed.
- [ ] Live FCM provider acceptance (deployment-dependent; not required for CI).
- [x] Phase3E–3H local implementation/acceptance passed sequentially;Phase3I gate recorded separately.

## Phase 3E — volunteer administration (local acceptance passed)

- [x] Design before implementation, forward migration0008, preserved legacy provenance.
- [x] Scoped volunteer views/counts and administrator-only membership lifecycle.
- [x] Active membership checks in Principal/request service/SQL; existing work preserved.
- [x] Owner-only future availability with versioning, overlap guards and immutable history.
- [x] Own consolidated request/task assignment endpoint; future sources tracked by phase.
- [x] 413 passed (136 unit/277 PostgreSQL), zero skips; focused101, fresh/upgrade0008, HTTP/Ruff/compile/whitespace passed.

## Phase 3F — events/camps and tasks (local acceptance passed)

- [x] Design before implementation, migration0009 preserving legacy unknown scope/history.
- [x] Event lifecycle/window management and capacity-safe Volunteer/donor registration.
- [x] Selected Volunteer shifts, response lifecycle, conflicts and transactional notifications.
- [x] Tasks/assignees, owner responses, reassignment, version checks and append-only activity.
- [x] Scoped aggregate event/task reports and own allocation assignment integration.
- [x] 446 passed (142 unit/304 PostgreSQL),zero skips; focused33,fresh/upgrade0009,HTTP/Ruff/compile/whitespace passed.

## Phase3G — meetings/attendance (local acceptance passed)

- [x] Design/migration0010; legacy unknown scope/lifecycle remains explicit.
- [x] Manager-scoped lifecycle,mode validation,target filters and stable recipient snapshot.
- [x] Owner-private detail/assignments; no URL or reason in generic notification/audit.
- [x] Manager attendance/corrections with SQL-required immutable history.
- [x] Absence ownership/decisions,atomic EXCUSED/history/outbox and concurrency guards.
- [x] 481 passed (150 unit/331 PostgreSQL),zero skips;forward0011 SQL corrections,fresh/upgrade,HTTP/Ruff/compile/whitespace passed.

## Phase3H — targeted notice board (local acceptance passed)

- [x] Design/migration0012;explicit legacy access import without invented delivery.
- [x] Draft/publish/schedule/cancel/pin/expiry/withdraw/archive lifecycles and versions.
- [x] Scoped target combinations,immutable publication recipients and idempotent fanout.
- [x] Restart-safe worker scheduling,retries/blocked work,authority rechecks and missed expiry.
- [x] Own acknowledgement,counts/outstanding report and bounded safe CSV export.
- [x] Private validated notice attachments,no OCR,integrity checks and safe orphan retention.
- [x] Focused45 passed,zero skipped;binary/CSV OpenAPI and legacy preservation covered.
- [x] 526 passed (163 unit/363 PostgreSQL),zero skips;fresh/upgrade0012,HTTP/Ruff/compile/whitespace passed.

## Phase3I — analytics,audit and recovery (local acceptance passed)

- [x] Design before implementation;forward0013 preserves baseline/applied migrations.
- [x] Scoped aggregate SQL,actual-participation contributions and bounded safe audited CSV.
- [x] Typed audit filters/cursor,safe metadata projection,domain snapshots and SQL immutability.
- [x] Durable backup jobs,leases/fencing/retries/schedules,health and private AES256-GCM verification.
- [x] Literal/distinct Super Admin approval,verified pre-backup and fixed isolated staging restore.
- [x] Real synthetic pg_dump/pg_restore/Alembic/Uvicorn200/200/401;no production cutover claim.
- [x] Bounded dry-run private inventory retains uncertain/in-flight objects;operator runbook.
- [x] Focused43 passed;174 unit+395 PostgreSQL=569 passed,zero failed/errors/skipped.
- [x] Fresh isolated-schema base->0013 and existing validation DB0012->0013 passed.
- [x] pip check/preflight,HTTP,Ruff,compile,OpenAPI,whitespace and baseline/secret review passed.
- [x] API/permission/service inventory,backup deployment template and acceptance documentation.
- [ ] Exact-SHA remote CI for new uncommitted increments after later authorized delivery.
- [ ] Production source/executor/staging ACLs,external storage/key escrow and controlled recovery drill.
- [ ] Live FCM/S3/Tesseract deployment acceptance where configured.

Phases3D–3I are implemented and locally validated sequentially. External-provider/
production deployment acceptance remains explicit;Flutter has not started and remains
on hold pending the user's acceptance/delivery process. This agent did not commit or push;
during the public-media task an external commit b731b0d recorded the prior Phase3D–3I work.

## Public Cloudinary media — implemented, local live acceptance completed

- [x] Inspect existing0013 implementation;preserve migrations0001–0013 and prior work.
- [x] Official SDK behind injected provider;validated configuration,random IDs,HTTPS URLs.
- [x] Purpose-separated public requisition pages/donor images;other files remain private.
- [x] Sequential fitz PDF rasterization,all ordered pages,configurable resource limits.
- [x] Direct JPEG/PNG bytes,MIME,size and SHA preserved;no original PDF public delivery.
- [x] Forward0014 document/page metadata,legacy backfill,donor history/retirements.
- [x] Forward0015 original-JPEG metadata correction;already-applied0014 preserved.
- [x] All-page OCR,protected extraction data,manual review and existing request RBAC.
- [x] Positive-rollback-only compensation;uncertain uploads/commits retain remote images.
- [x] Real race/concurrency/rollback/migration regressions;no previous security assertion removed.
- [x]203 unit+457 PostgreSQL=660 passed,zero failures/errors/skips;496 warnings retained.
- [x]2026-12-01 acceptance rerun:the same660 cases passed,zero failures/errors/skips,
  368.24s;existing0015 Uvicorn/HTTP and external-test-provider workflows passed again.
- [x] Fresh isolated-schema base->0015 and actual validation DB0013->0014->0015 passed.
- [x] Real Uvicorn health/auth and public-media HTTP workflows passed;Ruff/compile/whitespace passed.
- [x] API,design,operations,validation,environment and storage/privacy documentation updated.
- [x]2026-12-02IST strict completely-empty whole-database acceptance:operator-provisioned
  yrc_cloudinary_fresh_validation;actual base->0015;66 tables,427 validated constraints,
  182 valid indexes,154 enabled user triggers;real Uvicorn200/200/401 and clean shutdown.
  Complete evidence retained;database retained;existing validation DB unchanged.
- [ ] Exact-SHA remote CI for these uncommitted changes after later authorized delivery.
- [x]2026-12-02IST live synthetic Cloudinary acceptance:SDK ping;actual JPEG/PNG/PDF HTTP
  uploads;two ordered200DPI PNG pages;resource API image types;public200 delivery and
  exact bytes/SHA;donor replacement/history/commit safety;13/13 confirmed deletions.
  Owned synthetic schema removed;normal validation DB untouched;details/limits recorded.
- [x] Post-live official regression:203 unit+457 PostgreSQL=660 passed,zero
  failures/errors/skips,368.47s;496 warnings retained;pip/preflight/Ruff/compile/whitespace
  passed. Public0015 structure/data counts and source/credentials/Git index preserved.
- [ ] Cloudinary quota/retention/media-backup operational setup.
- [ ] Unknown-orphan reconciliation under a writer fence;automatic unknown-orphan deletion is absent.

See cloudinary-validation.md for exact evidence and limitations. No Flutter work started.
