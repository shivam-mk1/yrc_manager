# Phase 3E — volunteer administration design

Prerequisite local Phase 3D gate passed: 390 tests, zero skips, head0007. Existing
users/invitations/roles remain authoritative; this module does not provision accounts
or assign roles. Inspecting existing user_domains confirms membership had no lifecycle
flag, so historical deactivation requires a forward migration0008.

## Scope and permissions

New explicit grants: volunteers.view and volunteers.availability.view to Domain Lead,
Coordinator, YRC Admin, Super Admin; volunteers.membership.manage to YRC Admin and
Super Admin only, additionally requiring existing users.manage and can_manage_user
policy. volunteers.availability.own to Volunteer; assignments.own to every role.
No inheritance. Manager queries require an explicit domain and manages_domain;
self endpoints always derive identity. Directory exposes member IDs/name/role/active
and membership state, never email/phone/password. Counts are domain-scoped aggregates.

## Migration0008 and historical integrity

Extend user_domains with is_active (default true), version, optional activation/
deactivation timestamps and actor. Legacy rows retain unknown timestamps/attribution.
New membership transitions append membership_history transactionally and audit safely.
No hard deletion/truncation of membership/history. Deactivation does not erase request
work. Active domain_ids loaded into Principal exclude inactive memberships; assignment
eligibility checks (application and SQL) reject new/revived request assignments to
inactive memberships. Account provisioning remains existing invitation workflow.

One-time volunteer_availability windows use timezone-aware starts_at/ends_at, AVAILABLE/
UNAVAILABLE/CANCELLED, owner, version and timestamps. Immutable availability_history
preserves every create/change; no deletes. Serialize mutations by user lock; PostgreSQL
trigger takes the same owner lock and rejects overlapping noncancelled windows, even
through direct SQL. End>start, future creation/updates only; past history remains
readable and cannot be rewritten. Cancel by versioned state mutation, no deletion.
A cancelled window cannot be revived. Availability is not a medical/assignment promise.

## APIs and transactions

GET /volunteers?domain_id&search&is_active&membership_active&limit&offset; domain
counts and relevant request/task assignment summaries. GET /volunteers/{user_id}
uses the same domain scope. PUT /volunteers/{user_id}/memberships/{domain_id} with
{is_active,version} creates/reactivates/deactivates a membership, actor from Principal.
No role fields accepted. Every significant mutation and safe audit/history share one
transaction; expected version prevents stale changes.

GET/POST /me/availability; PATCH /me/availability/{id} with future timestamps/state/
version; GET /volunteers/{user_id}/availability?domain_id for scoped managers.
GET /me/assignments provides paginated request participation, existing task assignments
and future event/meeting sources when those schemas are introduced. Do not fabricate
unimplemented event allocations or audience obligations. Scope is current user only;
no endpoint accepts a replacement owner ID. Manager availability results include only
that domain's volunteer and safe assignment summaries.

## Acceptance

Unit contracts/aware timestamps; PostgreSQL membership deactivation/reactivation/
immutable history, cross-domain and escalation denial, existing request-tag rejection,
availability owner-only mutations, overlap/concurrency, version/past/cancellation,
pagination/search, consolidated assignment privacy, transaction rollback, SQL guards,
OpenAPI contracts and0007->0008 preservation. Complete existing suite, fresh migration,
real HTTP, pip check/Ruff/compile/whitespace before moving to Phase3F.
