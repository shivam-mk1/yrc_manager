# Phase 3F — events, allocations and tasks

Prerequisite Phase3E gate:413 passed, zero skips, head0008. Existing events,
event_registrations,tasks,task_assignees are extended, never recreated. Migration0009.

## Scope and permissions

Existing events.manage/tasks.manage remain explicit and domain-scoped. New events.view
and tasks.view granted to all roles (Volunteer reads require active domain membership
or own historical assignment); events.register,events.allocations.respond,tasks.respond
are explicit Volunteer self-service grants. Reports require reports.view + managed domain.
No donor contact fields appear in registrations/reports; donor targets require event
management plus donor.manage and authorization to that donor's domain. Actors are
always Principal-derived. Managers may list domain history; Volunteers see their own
registrations/allocations and assigned tasks only. Cross-domain resources return404.

## Schema and lifecycle

Add nullable domain_id/version/cancellation_reason to legacy events/tasks; old rows
with unknown domain remain preserved and inaccessible until explicit operator
reconciliation. Do not invent domain or actor attribution. New records require a real
active domain. Registration windows use opens_at/closes_at, with closes<=event starts.
Add REGISTRATION_CLOSED to existing event states to model closing without reverting
to PLANNED. PLANNED->REGISTRATION_OPEN->REGISTRATION_CLOSED->ONGOING->COMPLETED;
nonterminal states may CANCEL with reason. No automatic medical or attendance decisions.
Managers explicitly start/complete events; time alone never marks attendance.
Versioned edits are allowed before ONGOING; terminal history immutable.

Registration: REGISTERED->SELECTED/WAITLISTED/REJECTED/CANCELLED;
WAITLISTED->SELECTED/REJECTED/CANCELLED; SELECTED->ATTENDED/CANCELLED;
ATTENDED/REJECTED/CANCELLED terminal. Volunteers register/cancel only themselves;
ATTENDED may be set by manager only while event ongoing/completed. Event-first locks
serialize capacity; REGISTERED/SELECTED/ATTENDED reserve capacity, WAITLISTED does not.
Full initial registrations explicitly become WAITLISTED. SQL guards enforce capacities,
target identity and lifecycle, including direct SQL/concurrent mutations.

Allocations reference an event's selected Volunteer registration and active membership.
Role/responsibility, bounded shift interval, actor,version,status and append-only history.
ASSIGNED->ACCEPTED/DECLINED (owner), ACCEPTED->COMPLETED (owner/manager), active
states->CANCELLED (manager). Reassignment creates auditable cancelled/new allocations;
no hard deletion. Shifts stay inside event bounds; overlapping active volunteer shifts
are rejected across events, serialized by owner locks. Cancel registration/event
cancels active allocations transactionally, preserving previous work/history.

Tasks retain OPEN/IN_PROGRESS/COMPLETED/CANCELLED. OPEN->IN_PROGRESS/CANCELLED,
IN_PROGRESS->COMPLETED/CANCELLED. Assignment retains ASSIGNED/ACCEPTED/COMPLETED/
DECLINED and adds CANCELLED for explicit manager withdrawal, avoiding a fabricated
volunteer decline. Declined/cancelled assignments may be reassigned with a new version
and preserved history. Owner ASSIGNED->ACCEPTED/DECLINED, ACCEPTED->COMPLETED.
Accepted work starts the task; all active assignees completed may complete it. Task
completion requires no unfinished active assignments; cancellation preserves history.

## Transactions/APIs

Event-first then target-user locks; task-first then assignee locks. Optimistic versions
for edits/transitions. SQL cross-table guards + append-only event/task/allocation
activity. Every mutation, safe audit and static notification/outbox share one transaction.
Outbox emits allocation/task assignment and significant changes with stable version keys.

/api/v1/events create/list/detail/update; /{id}/state; /{id}/registrations create/list,
/{registration_id} state; /{id}/allocations create/list,/{allocation_id} state;
/{id}/history; /{id}/report. /tasks create/list/detail/update,/{id}/state,
/{id}/assignees create/update/list,/{id}/history; /tasks/report aggregates domain/date.
Explicit typed contracts and bounded pagination. Existing /me/assignments gains own
event allocations; domain volunteer task counts now query scoped task data.

## Tests

Actual PostgreSQL event state/window/domain/version/privacy, capacity race and duplicate
registration, donor scope, allocation registration/membership/shift conflicts, owner
responses, tasks transitions/reassignment/completion, scoped counts, notification
atomicity, rollback, immutable history, legacy0008 preservation, OpenAPI. Unit interval/
transition contracts. Full gate/fresh+upgrade/HTTP/Ruff/compile before Phase3G.
