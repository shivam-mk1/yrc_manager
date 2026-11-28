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

## Phase 3B — request volunteer coordination (CI gate pending)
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
- [ ] Full Alembic fresh upgrade through 0004 via normal database connection.
- [ ] Focused/full PostgreSQL integration and real HTTP smoke pass, zero skips.
- [ ] Ruff execution passes (compilation/Flake8 currently pass).
- [ ] Commit after all required local checks pass; push and inspect exact-SHA green CI.

Phase 3B is not complete. No commit or next increment while required checks are blocked.
See phase3b-validation.md.

## Phase 3 — operational APIs (increment order)
- [x] Private upload finalization, OCR jobs and manually reviewed blood requests (Phase 3A CI).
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
