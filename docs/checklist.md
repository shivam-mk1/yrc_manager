# Implementation checklist

Status is evidence-based. Unchecked items are not implemented.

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
- [ ] Independently compare successful run's head SHA (run metadata inaccessible).
- [x] Forward migration 0003: verified slips, OCR leases and request/file integrity.
- [x] Private local storage adapter and configurable optional S3 adapter.
- [x] Bounded signature/MIME/extension/parser-validated requisition upload.
- [x] Durable OCR queue/leases, Tesseract provider and explicit disabled-provider behavior.
- [x] Reviewed/manual request creation with mandatory owned verified slip, immediately OPEN.
- [x] Minimized listings, scoped details/documents/OCR and safe request history.
- [x] Unit/security and real-PostgreSQL integration test implementations.
- [x] API and operations documentation.
- [ ] Expanded PostgreSQL suite and fresh migration 0003 pass with zero skipped cases.
- [ ] Successful Phase 3A GitHub Actions run and review of artifacts.
- [ ] Configured real OCR/S3 deployment acceptance where those providers are used.

Phase 3A is implemented but **not marked complete** until its CI gate passes.
Do not proceed to Phase 3B or Flutter. See phase3a-validation.md.

## Phase 3 — operational APIs (increment order)
- [ ] Private upload finalization, OCR jobs and manually reviewed blood requests.
- [ ] Scoped request views, tagging/removal, independent participation and activity.
- [ ] Transactional in-app notifications, push adapter, outbox worker and retries.
- [ ] Donor matches separately from completed Self/Arranged donations.
- [ ] Donor search/history, calendar intervals, optional post-donation photograph.
- [ ] Atomic goodies handover and separately authorized audited overrides.
- [ ] Volunteer administration, availability and assignments.
- [ ] Events/camps, registrations, allocations, tasks and reports.
- [ ] Meetings, audiences, attendance and absence requests.
- [ ] Targeted notices, scheduled notifications and acknowledgement.
- [ ] Scoped analytics, audit queries, backup and authorized recovery workflow.
- [ ] OpenAPI contracts and integration tests for each increment.

## Phase 4 — Flutter
- [ ] Create Flutter application, theme, Riverpod injection and HTTP/session layer.
- [ ] Authentication and five role-specific dashboards/navigation.
- [ ] Upload/OCR review, request list/details and coordination.
- [ ] Directory, matches, donations/history/photos and Goodies Desk.
- [ ] Integrate remaining modules with real APIs; no placeholder controls.
- [ ] Mobile/tablet/desktop accessibility, loading/empty/error/retry/session states.

## Phase 5 — verification
- [ ] Mandatory verified slip + manual OCR correction tests.
- [ ] Tag notifications and non-tagged participation tests.
- [ ] Self/Arranged identity, student validation and optional photo tests.
- [ ] Calendar-boundary/unknown interval history tests.
- [ ] Goodies permissions, atomic duplicate protection and oversight tests.
- [ ] Role/domain/field-level authorization and session expiry tests.
- [ ] Flutter widget and end-to-end critical workflows.

## Phase 6 — operations
- [ ] Complete setup/deployment/provider/retention documentation.
- [ ] Dependency/security review and production identity separation.
- [ ] Backup encryption, restoration drill and recovery evidence.
- [ ] Production acceptance and release checklist completed.
