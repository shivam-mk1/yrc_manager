# Phase3G — meetings, audiences, attendance and absence

Prerequisite Phase3F local gate:446 passed,zero skips,head0009. Extend existing
meetings/meeting_attendance through0010. No existing migrations are rewritten.

## Data/scope

New meetings have active owner domain,aware start/end,mode,mandatory flag,version,
DRAFT/SCHEDULED/COMPLETED/CANCELLED. Existing meetings lacking domain/lifecycle
remain LEGACY with unknown scope; no fabricated obligations/history. ONLINE requires
http(s) URL; OFFLINE requires nonblank venue. All details/URLs are restricted to an
explicit manager in owner-domain scope or a snapshotted recipient. No public URLs.

Target configuration: domain IDs(default owner domain),role IDs(optional),explicit
active user IDs(optional). Selected-only mode uses include_domain_members=false and only explicit user IDs.
Default include_domain_members=true recipient semantics: union of explicit selected users and
active members matching at least one target domain AND any configured role; no role
rows means all roles within target domains. Selected users are not a path around
manager scope: every selected user must have an active membership in a domain the
actor manages. Every target domain must be manageable by actor. Lists are bounded
in request contracts; recipient materialization is set-based SQL,not whole-table Python.

DRAFT edits may replace audience config. DRAFT->SCHEDULED snapshots recipients,
role and mandatory obligation,then inserts generic notification/outbox rows atomically.
Later membership/role changes do not rewrite snapshot or historical attendance duties.
Scheduled detail corrections require reason and version; audience/mandatory flag is
frozen. Times alone do not fabricate attendance. SCHEDULED->COMPLETED; nonterminal
states->CANCELLED with reason. No missing record is silently converted to ABSENT.

## Permissions and contracts

Existing meetings.manage/attendance.manage remain explicit and domain-scoped.
New meetings.view,attendance.view_own,absence.request default all roles. No hierarchy
inheritance. Attendance manager may query/mark within meeting owner domain; Volunteers
can view only their own attendance and cannot mark themselves PRESENT. Meeting managers
can inspect meeting history; absence reasons are visible only to owner/authorized
attendance manager and never copied to generic activity,audit or notification text.

Attendance values remain PRESENT/ABSENT/EXCUSED/LATE. First mark uses version0;
existing correction requires current version and meaningful reason. Append-only typed
attendance history preserves previous/new state,actor,time,protected correction reason.
No hard deletion. Existing attendance rows retain unknown original provenance.

Absence:one request per meeting/user;only snapshotted recipients for a scheduled,
upcoming meeting may request(reason required). REQUESTED->APPROVED/REJECTED by scoped
attendance manager,or WITHDRAWN by owner before decision. Decisions require reason.
Approval inserts EXCUSED attendance atomically only if no attendance already exists;
existing final attendance requires the separate audited correction path. No silent
overwrite. Concurrent decisions use meeting-first then absence/attendance row locks.
Append-only decision history,operational safe activity and notification/outbox/audit
share the same transaction. Repeated/terminal operations return409/422,not duplicate rows.

## APIs

/api/v1/meetings create/list/detail/update,/{id}/state,/{id}/audience (manager paginated),
/{id}/attendance (manager list),/{id}/attendance/me,/{id}/attendance/{user_id} PUT,
/{id}/absence-requests POST/GET,/{id}/absence-requests/{request_id} PATCH,
/{id}/history and /{id}/report. Every contract explicit; lists bounded and scoped.
Existing /me/assignments gains upcoming SCHEDULED snapshotted meetings only,with no
arbitrary user parameter. No meeting URL appears in consolidated assignment responses.

## SQL/acceptance

0010 adds audience/filter/snapshot/absence/history tables,versions,indexes and guards
for state/identity/mode,recipient attendance/absence consistency and immutable history.
Snapshots/history cannot UPDATE/DELETE/TRUNCATE. Existing tables remain intact.
Unit aware intervals/mode/URL/owner spoof contracts; PostgreSQL audience combinations,
publication snapshot stability/cross-domain privacy,attendance correction ownership,
absence duplicate/concurrent approval/withdrawal,atomic EXCUSED/outbox rollback,
append-only guards,legacy0009 upgrade,OpenAPI. Full gate,fresh+upgrade,HTTP,Ruff and
compile before Phase3H. No production provider or actual attendance is claimed.

## Review correction — forward0011

After0010 was applied,independent direct-SQL regressions reproduced five gaps:
NULL decision reasons passed SQL's three-valued CHECK evaluation;scoped meeting end
could be nulled;inserted recipients could have wrong mandatory flags or fall outside
configured targeting;attendance-bearing times were protected only by the service.
0010 remains immutable. Forward0011 adds explicit nonnull constraints,an independent
historical-interval trigger,and extends snapshot insertion validation against the
actual immutable-at-publication targeting configuration. Existing inconsistent reason/
interval data causes upgrade failure for explicit reconciliation,never silent edits.
Historical recipient role/membership snapshots are not re-evaluated at upgrade because
legitimate later membership changes must not rewrite past obligations. New recipient
insertions are checked at their real snapshot time. No new permissions or API states.
Phase3G acceptance head becomes0011;subsequent increments begin0012.
