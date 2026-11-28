# Phase 3B — coordination design recorded before implementation

Baseline: 4a0f9af26ba52603adc012e7d05d82139c071a64, user-verified Phase 3A
run 46135594486: 126 passed, zero skipped, fresh PostgreSQL 16 migration 0003,
HTTP probes, Ruff and compilation passed. Preserve migrations 0001–0003 and the
existing authentication, permission grants and original participation rows.

## Separate origin, assignment and reported work

Keep participation_source and tagged_by_user_id as immutable **origin** fields.
A self-joined member later tagged keeps SELF_JOINED and a null original tagger.
Add tag_active, current_tagged_by_user_id, tag_assigned_at, tag_removed_at,
tag_removed_by_user_id and tag_version. A new tag generation increments tag_version;
removal/decline ends that generation without deleting the row. Add version, incremented
on each row update, for optimistic self-status updates. Existing tagged rows are
backfilled from known original attribution; unavailable/withdrawn/done rows have no
active tag. Unknown historical removal attribution stays unknown, never fabricated.
Append a LEGACY_SNAPSHOT activity for each existing row, explicitly not a reconstruction
of unknown past transitions. New activity has request/actor/participant/event/time and
only typed status/tag-generation columns, with no free-text/JSON payload.

All work retains one UNIQUE(request_id, volunteer_user_id) row. Removing a tag leaves
participation_status unchanged. An ACKNOWLEDGED/WORKING/DONOR_FOUND volunteer stays
active after untagging. NOTIFIED alone never grants sensitive access. Activity records
preserve earlier work even after withdrawal/rejoin changes the current status.

## Scope, grants and statuses

Eligible requests: OPEN, IN_PROGRESS, PARTIALLY_FULFILLED, in an active domain.
Terminal requests reject coordination mutations with 409; scoped reads remain allowed.
Managers require request.view + request.manage; tagging/removal additionally require
request.tag_volunteers. Use Principal.can and Principal.manages_domain, never implicit
hierarchy grants. Out-of-domain requests return 404. Tag targets must be active
Volunteer users with membership in the request domain. A target can never be supplied
as an actor/tagger. Managers tag/remove/list; they do not fabricate another member's
progress report or donation outcome.

Add request.participate, granted explicitly to Volunteer by default. Self operations
also require request.view, active Volunteer identity and active request-domain membership.
No prior tag is required. Configuring grants does not bypass Volunteer target identity.
No donor permissions are changed by joining. The existing sensitive_access seam remains
request-specific and additionally requires current participation permission/domain scope.
Participation-based sensitive/feed access ends when the request becomes terminal;
history and manager/creator access remain intact. Historical rows alone do not reopen it.

## Transition matrix

| Operation/current status | Next status | Conditions |
| --- | --- | --- |
| Self-join: no row | WORKING | No tag required |
| Self-join: NOTIFIED, UNAVAILABLE, WITHDRAWN | WORKING | No active tag; retain original row |
| Acknowledge: NOTIFIED | ACKNOWLEDGED | Active tag required |
| Decline: NOTIFIED | UNAVAILABLE | Active tag required; deactivate tag |
| Own update: ACKNOWLEDGED | WORKING, UNAVAILABLE, WITHDRAWN | Decline/withdraw deactivate any tag |
| Own update: WORKING | DONOR_FOUND, WITHDRAWN | Finding donor is only a progress report |
| Own update: DONOR_FOUND | WORKING, WITHDRAWN | No donation completion implied |
| Re-tag: UNAVAILABLE, WITHDRAWN | NOTIFIED | New assignment requires a fresh response |
| Re-tag: NOTIFIED, ACKNOWLEDGED, WORKING, DONOR_FOUND | unchanged | Preserve work; new tag generation |
| Remove tag | unchanged | Active tag and matching tag_version required |

Identical/duplicate operations or stale versions: 409. Other impossible transitions:
422. DONE cannot be created/assigned by these APIs; existing DONE is retained and
cannot rejoin/re-tag here. No donation/match/status-fulfillment API is introduced.
PATCH requires row version; DELETE requires tag_version to prevent a retried removal
from affecting a newer assignment. Duplicate joins/tags are rejected, not silently
reapplied. Re-tagging after removal legitimately produces a new notification once.
Tag POST carries expected_tag_version (default zero for the initial assignment);
re-tagging supplies the current generation. A replay of the original POST after
removal therefore cannot silently create another assignment/notification.

## Atomicity, database enforcement and notifications

Lock request first, then participant, for every mutation, serializing same-request
creation and terminal-state checks. SQL uniqueness remains the final guard. Target
identity/membership reads lock target user/domain-membership rows during eligibility
checks. SQL triggers enforce request eligibility, Volunteer/domain association on
activation, immutable origin, tag lifecycle and the same work-transition boundaries.
Existing invalid historical rows remain preserved until a new activation is attempted.
Activity uses composite request/participant FK and SQL UPDATE/DELETE/TRUNCATE guards.
Participant rows cannot be deleted; history survives tag removal and request cancellation.

Tag, activity, static-text recipient notification and manager audit commit in one
transaction. A notification has a unique activity FK and must reference that event's
request/participant. SQL checks restrict coordination notification context and push
status NOT_REQUIRED. No external push/outbox/credentials/delivery claim in this phase.
Removal of an active tag generates one removal notification; decline/withdraw does
not notify the participant about their own action.

Participants/assignment list: scoped managers only, typed IDs/state, no contact data.
Own participation: own row only. Activity feed: scoped managers or active eligible
participants in that request, never historical-row existence alone. Inbox and read
state: recipient only. Request status history remains untouched.

Migration 0004 is forward-only; no baseline rewrite, table recreation, deletion,
new dependency or new service. Existing GitHub Actions discovers all tests, migrates
to head and requires zero skips. Do not commit before the required local gates pass;
do not mark Phase 3B complete or start the next increment before exact-SHA green CI.
