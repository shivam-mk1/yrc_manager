# Implementation checklist

Status is evidence-based. Unchecked items are not implemented.

## Phase 1 — analysis
- [x] Inspect repository and ancestor instructions (no AGENTS.md found).
- [x] Read complete supplied SQL and product document; inspect mockup.
- [x] Record technology choices, schema findings and safe ambiguity resolutions.
- [x] Establish phased implementation order.

## Phase 2 — database and security foundation
- [x] Preserve reference SQL as immutable baseline migration.
- [x] Add versioned authentication/domain/permission hardening migrations (execution pending).
- [x] Add validated contracts, database layer and transaction boundaries.
- [x] Implement invitation-only access, sessions, logout and login throttling (integration pending).
- [x] Enforce permissions and prevent administrative escalation (policy unit tests pass).
- [x] Add local infrastructure, bootstrap command and synthetic development seed (execution pending).
- [ ] Execute migration and authorization integration tests on PostgreSQL.

Validation gate: 31 local unit tests pass; 42 database/HTTP integration cases are
written but skipped without PostgreSQL. The no-skip validation command fails
explicitly on missing prerequisites. Startup was attempted and failed due to
missing runtime dependencies. Liveness and database readiness endpoints are
implemented; live checks remain pending. Phase 2 is **blocked**, not complete;
see `validation.md`. Do not begin Flutter while this gate remains unresolved.

- [x] Configure GitHub Actions with an ephemeral PostgreSQL 16 service, clean-database
  Alembic upgrade, actual Uvicorn HTTP smoke checks and no-skip 31+42 test execution.
- [ ] Obtain an actual passing GitHub Actions run and review its artifacts. No remote
  or dispatch credentials are configured locally; installation/socket restrictions persist.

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
