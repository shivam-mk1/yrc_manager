# Phase3H — targeted notices,scheduled publishing and acknowledgements

Prerequisite Phase3G local gate:481 passed,zero skips,head0011. Migration0012 extends
existing notices/notice_audience_roles and reuses private file storage and durable
notification infrastructure. No earlier migration is rewritten.

## Legacy access and lifecycle

New notices:DRAFT->PUBLISHED or SCHEDULED->PUBLISHED;scheduled cancellation->DRAFT;
PUBLISHED->WITHDRAWN/EXPIRED;WITHDRAWN/EXPIRED/DRAFT->ARCHIVED. Terminal publication
cannot be replayed under the same ID. Published text/audience/ack obligation are frozen;
manager pin/unpin may change independently,versioned and audited. Expiry is excluded
from active reads immediately by timestamp,even before durable worker updates state.

Existing published records retain known published state and original timestamps.
Migration imports their CURRENT eligible active-user access into recipient snapshots
with explicit origin LEGACY_CURRENT_ACCESS and actual migration timestamp. This is
not fabricated original publication/delivery evidence;no historical notifications,
acknowledgements or actor attribution are invented. Existing no-role-row convention
selects all active users;role rows filter current eligibility exactly as before.
Existing unpublished records with unknown lifecycle remain LEGACY,hidden from active
board and available for manager reconciliation. Legacy required_ack defaults false.

## Targeting and scope

notices.view/notices.acknowledge explicitly default all roles. Existing notices.manage
remains Coordinator/YRC Admin/Super Admin by default,not Domain Lead. Owner domain may
be NULL for organization-wide notices,allowed only to a global manager;scoped notices
require manages_domain. Reports/exports require notices.manage +reports.view.

Audience explicitly chooses all_active or filters. all_active cannot combine filters.
Filtered audience:explicit selected users UNION active users matching any configured
domain AND any supplied role. Empty role rows means all roles;empty domains means owner
domain for a scoped notice,or all active domains/users for an authorized global notice.
Selected-only mode disables filter matching and requires selected user IDs. Every domain
and selected user must be inside actor scope;Domain Lead cannot target globally merely
because a configurable manage permission is granted. New publication materializes a
deterministic recipient/role/required-ack snapshot;later role/domain changes do not
rewrite it. SQL validates recipient eligibility/obligation at insertion;immutable
snapshots and parent locks protect concurrent publication/config edits.

## Scheduling and transactions

Standalone Phase3D worker invokes bounded notice scheduling/expiry before delivery,
even with push disabled. Claim due rows FOR UPDATE SKIP LOCKED;publication,snapshot,
static notification/outbox,history and audit commit together. Retry sees published state
and creates no duplicate notifications. No external send or in-memory scheduled task.
Creation/draft edits/target changes/scheduling/cancellation/pin/archive/version changes
are transactional;append-only history stores safe field names,states,actor/time and
attachment references,not notice body or patient/donor data in audit JSON.

## Attachments/acknowledgement

Dedicated draft-only upload accepts signature/parser-validated PDF/JPEG/PNG using
existing limits/private storage/random keys/SHA256. Asset type NOTICE_ATTACHMENT,
verified metadata and attachment commit atomically after storage success;no OCR jobs.
Draft replacement preserves old/new asset references in immutable history. Never
clean up after uncertain DB commit;retain private objects for safe reconciliation.
Downloads require manager scope or currently active publication recipient. No public
URLs/keys,unrelated file reuse or historical draft attachment exposure to recipients.

Acknowledgements derive owner from Principal,require active eligible publication with
required_ack=true,and use unique notice/user with immutable history. Repeats return same
ack,without duplicate audit. Counts/outstanding recipients are manager-scoped,paginated;
bounded CSV export contains UUID/role/ack timestamp only,with formula sanitization.
No unrestricted donor contacts or private attachment URLs in reports.

## API/tests

/api/v1/notices create/list/detail/update;/{id}/publish,schedule,cancel-schedule,pin,state;
/{id}/targeting,recipients,history,acknowledge,acknowledgements,acknowledgements/export;
/{id}/attachment upload and /files/notice-attachments/{asset_id}/content download.
All bodies/responses typed;pagination bounded;versions prevent stale mutations.

Unit targeting/contracts/CSV safety;real PostgreSQL targeting combinations,legacy
access preservation,snapshot stability,cross-domain privacy,publishing/retry/expiry,
scheduler restart/concurrency,ack idempotency/SQL immutability,upload validation/
ownership/integrity/no-OCR/rollback/private orphan retention,notification atomicity,
OpenAPI,fresh0012 and0011 upgrade. Complete gate before Phase3I. No live FCM/S3 claim.


Scheduling failures use durable attempt/max/due/error/blocked fields on the notice.
A savepoint rolls back publication/snapshot/outbox,while the outer locked transaction
records a safe retry code/backoff/history. At the bounded limit work remains SCHEDULED
and visibly blocked for manager cancel/review/reschedule,never silently discarded.
A schedule whose expiry elapsed before publication becomes EXPIRED with no invented
published_at,recipient snapshot or notification. Row locks suffice because publication
contains only SQL,no external I/O;process death releases locks and rolls back atomically.


Scheduled authority is rechecked at execution using the stored authenticated
scheduled_by_user_id,current active account,explicit notices.manage grant,domain
membership/scope and active owner domain. Revocation parks work as visibly blocked
AUTHORITY_REVOKED,with no publication or delivery. This reuses Principal policy and
existing invitation-style authority re-evaluation;it is not a second login mechanism.
Background publication audit actor remains NULL(system),while the real scheduling
actor remains attributable in history and parent metadata.
