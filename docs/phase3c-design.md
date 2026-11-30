# Phase 3C design — recorded before implementation

Baseline inspected: main at 6763029343c78cf3eafa603a53e4cb23dd9f41d2, clean tree.
Remote/CI metadata fetch currently fails; Phase 3B green status is not assumed.
Preserve migrations 0001–0004, auth/RBAC, request coordination and storage.

## Flow and privacy

Directory returns typed, paginated name/group/category/active/tracking summaries,
never phone/email/roll. Full donor details/history require own person identity,
donor.manage in the profile domain, or a request_id with an actual donor match and
existing active sensitive_access. Request-scoped history is limited to that request.
Contact search is exact normalized and requires donor.manage with domain scope;
it never returns contacts in directory results. No donor grants are acquired by joining.

Donor creation/update uses complete validated identities. Contacts are normalized;
registry and contact-key advisory locks serialize application identity creation. The
small organization registry lock is acquired before person/profile locks to avoid
cross-contact deadlocks; reads remain concurrent. A candidate
collision returns 409 rather than automatically merging by phone/email. Explicit
person_id plus an exact complete identity match can reuse a YRC person, with the
same person_id UNIQUE donor profile. Existing donor_id reuse for arranged entry
requires an exact complete supplied identity/profile match; no general donor edits
are granted to donation.record. Linked account contact edits require users.manage
as well as donor.manage; self-profile flow does not accept identity overrides.
Deactivate profiles instead of deleting. Legacy owner/domain stay NULL/unknown.

## Match and donation transactions

Matches require request.view/manage/matches.manage and manages_domain on an eligible
request. Recorder/arranger always come from Principal. IDENTIFIED -> CONTACTED or
DECLINED/WITHDRAWN; CONTACTED -> CONFIRMED or DECLINED/WITHDRAWN; CONFIRMED ->
DECLINED/WITHDRAWN, or DONATED only inside donation creation. Terminal states cannot
reopen. Version checking rejects stale updates. Active request/donor pair uniqueness
prevents duplicates. No compatibility or medical suitability inference is made.

Request-first lock order, then match, identity/profile and donation. Recording SELF
uses the authenticated user's existing person and optional explicit blood/category
self_profile. ARRANGED requires complete donor details, safely resolving/reusing
identity without donor.manage. ARRANGED additionally resolves the authenticated
arranger's users.person_id and rejects equality with donor_profiles.person_id, using
person IDs rather than names or contact fields. Donation without request requires explicit active
domain membership/management; with request it requires existing sensitive_access.
Match-linked entry requires CONFIRMED and identical request/donor. Insert immutable
snapshots and active rule months, transition match, insert match/goodies history and
audit in one transaction. Require UUID idempotency_key per recorder for retry safety.
Future dates are rejected using Asia/Kolkata calendar date; retrospective entry allowed.

## Forward migration 0005

Add donor active/domain/creator/version metadata, donation domain/idempotency/goodies
version and match version. Safely derive legacy donation domain only from existing
request, never invent standalone domain or past actors. Add match and goodies history
with typed states/attribution, SQL immutability for UPDATE/DELETE/TRUNCATE and legacy
snapshots marked as such. Core donation fields cannot update; photo/goodies are the
only allowed mutable fields. Add deferred relationship/history checks: DONATED iff
one corresponding donation, same request/donor, and current goodies version matches
its event. Unique donor-match donation and photo prevent reuse. SQL validates SELF
person, arranger, nonblank snapshots, active interval snapshots and verified photo
classification/uploader. Prevent hard deletion of donors, matches, donations/history.
Preflight irreconcilable existing cross-links; stop with reconciliation error rather
than deleting or fabricating data. No prior migration rewritten.

## Post-review correction — forward migration 0006

The original 0005 acceptance run passed 345 cases, but subsequent PostgreSQL review
found a photo commit/cleanup race and allowed same-person ARRANGED entries. That
passing run did not cover either edge case and is preserved as historical evidence.
Migrations 0001–0005 are already applied/validated history and remain byte-identical.

0006 adds enforce_arranged_donor_identity and a separate BEFORE INSERT/identity-column
UPDATE trigger. It locks/reads the existing profile and arranging user and rejects
same-person ARRANGED entries with SQLSTATE 23514, leaving all 0005 integrity/history
triggers in place. A preflight refuses inconsistent existing entries for explicit
audited reconciliation; it never deletes, reclassifies or fabricates historical data.
No role grants, columns or normal SELF behavior change. Downgrade remains prohibited.
Readiness and fresh migration checks use shared head 0006.

Permanent PostgreSQL regressions hold a real photo transaction open across an injected
commit failure, verify another connection cannot yet see its row, then commit it and
retrieve the retained object through authorized hash/size-verified HTTP access. Other
cases cover lost acknowledgements after successful commit, unacknowledged rollback,
invalidated connections and the existing confirmed-rollback/storage/attachment paths.
ARRANGED tests cover own-profile and own-person resolution, matched-request rollback,
other members/external donors, SELF preservation, independent direct SQL rejection,
and upgrades that preserve valid history or safely refuse inconsistent legacy data.

The existing validation database upgrades from its applied 0005 to 0006. A separate
fresh base-to-0006 check uses the authorized test database while it still has no user
tables, before the full suite. Both are retained; no existing database is dropped or
reset. Integration fixtures continue to use their own random schemas, excluding
public, even after the test database's public schema contains the fresh base install.

## Tracking, photos and goodies

Reusable calendar-month utility clamps month ends, handles leap years and computes
elapsed/remaining days from latest donation (date/created_at/id descending). Estimates
use immutable applied-month/category snapshots; UNSPECIFIED yields no estimate.
Rule values come from active SQL configuration, missing/invalid rule -> 503.
Directory `configured_interval_months` reports the active profile rule, while
`interval_months`/estimated date report the latest donation's applied snapshot.
Wording: Organizational donation tracking estimate — not medical eligibility or clearance.

Dedicated image-only photo endpoint reuses private Storage and signature/decoder
validation. No requisition classification or OCR job. Recorder uploads their own
asset once; no replacement endpoint. Recorder or explicitly scoped donor/request
manager can retrieve, never request.view alone. Store bytes first; asset/attachment/
audit transaction follows. The transaction is explicitly managed: once a commit has
been attempted, every exception retains private bytes regardless of later visibility.
Before a commit attempt, synchronous deletion requires an acknowledged rollback on
a non-invalidated connection with no transaction remaining. Lost rollback acknowledgements,
invalidated connections and failure to establish a transaction also retain private bytes.
A fresh SELECT returning no row is never evidence that an uncertain transaction cannot
commit. Storage write failure before any database writes may clean its random unused key.
There is no automatic orphan-cleanup worker; uncertain private objects require later
operator reconciliation that establishes transaction completion as well as absence of
references. A single absence query alone is insufficient. This protects committed files;
it does not claim automatic orphan removal or a resolved retention policy.

Routine goodies requires goodies.view + goodies.mark_provided and donation domain
management. Existing grants remain unchanged. Monitoring requires goodies.view and
scope, never contact exposure. Override requires goodies.override, meaningful reason
and current version; only PROVIDED -> PENDING corrections, so override cannot serve
as ordinary handover. Conditional updates and immutable versioned events preserve
old attribution. Unknown legacy standalone domain is globally scoped admin/Coordinator
monitoring only, not routine Domain Lead distribution.

## Tests and delivery gate

Unit: identity/contract validation, month-end/leap/rollover/dynamic estimates, match
transition rules. Real PostgreSQL: role/privacy/domain rejection, duplicate identity,
self/arranged attribution, request/match mismatch and deferred commit failures,
snapshot/history immutability, rollback/concurrency, optional image/no OCR and hash/
size/authorization failure, goodies duplicate/override/attribution. Preserve all older
tests. Existing CI discovers additions and migrates to 0006 with zero skips required.
Run focused/full required suite, fresh Alembic, real HTTP, Ruff, compile and diff check.
No commit/push. Do not mark complete without passing real PostgreSQL/CI evidence.
