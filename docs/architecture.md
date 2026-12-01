# YRC KIIT architecture and reference review

## Evidence and decisions

Reviewed in full: `app/yrc_kiit_schema.sql`, `app/yrc_kiit_ui_design.md`,
and `app/YRC KIIT UI mockup image.png`. At initial project analysis no application existed;
subsequent implemented modules and evidence are documented below.
The reference files are preserved unchanged. The mockup establishes white surfaces,
restrained maroon/red actions, modest corner radii, compact tables, desktop sidebars
and mobile navigation. Its sample names and metrics must not become application data.

Technology decisions, recorded before implementation:

| Layer | Choice | Reason |
| --- | --- | --- |
| Client | Flutter/Dart, Material 3, Riverpod | One responsive application; injected repositories and explicit asynchronous state |
| API | Python 3.12+, FastAPI, Pydantic | Typed validation, dependency-injected authorization, generated OpenAPI |
| Persistence | PostgreSQL 16+, SQLAlchemy Core, psycopg 3, Alembic | Preserve PostgreSQL-specific reference DDL and views; explicit transactions and versioned migrations |
| Authentication | Argon2id passwords; random opaque bearer sessions stored only as SHA-256 hashes | Immediate logout/revocation and permission changes; no public registration or long-lived embedded role claims |
| Documents | Private S3-compatible storage through an adapter | Separate document bytes from SQL; authorized private backend streams |
| OCR | Asynchronous worker and provider adapter | Keep raw extraction/confidence separate from confirmed request values; manual recovery on OCR failure |
| Notifications | SQL notifications and transactional outbox; FCM adapter | Durable tag notifications and retriable delivery without holding API transactions open |
| Delivery | Containerized API/worker, PostgreSQL; Flutter web/mobile builds | Single backend framework and Flutter frontend |

The initial authentication/database foundation did not include storage or OCR.
Phase3A added them;Phase3D adds optional durable push. Flutter remains on hold.

## Schema findings and planned refinements

1. The role order is correct: larger reference hierarchy numbers mean more authority.
   Permissions will use explicit database grants, without automatic inheritance.
   Otherwise Coordinator would inherit routine goodies distribution contrary to the product rules.
   Remove routine `goodies.mark_provided` from Coordinator/YRC Admin/Super Admin defaults;
   retain Domain Lead, and add a separate audited override permission for Super Admin/YRC Admin.
   Coordinator receives monitoring access, and can be delegated distribution explicitly later.
2. Domain profiles, membership, ownership and availability are absent. Add domains,
   memberships and domain references to operational records. Blood Donation is the first
   domain. Coordinators/Admins can operate across domains; Domain Leads are scoped to membership.
3. There are no invite/session tables, case-insensitive login uniqueness or brute-force
   controls. Add hashed, expiring, single-use invites; revocable hashed sessions; durable login throttling.
   YRC Admin must not grant Super Admin, modify peer administrators or escalate itself.
4. A mandatory file FK proves metadata exists, not that private bytes were uploaded or
   that the file is a slip. Add verified-upload metadata and validate ownership, type,
   storage completion and OCR/file correspondence. Failed OCR must still allow manual entry.
5. A match can be marked DONATED without a donation; donations can reference unrelated
   donors/requests/matches or the wrong SELF person. Add deferred database integrity
   checks and transaction-level checks. Count only completed donations for fulfillment.
6. A request-volunteer row conflates tagging and participation. Preserve the existing
   table and add tag state and participation timestamps; untagging must not erase work.
   Use append-only activity records. Self-joining never requires a prior tag.
7. Pending/provided goodies columns already prevent duplicate per-donation records.
   Updates must be conditional and atomic; repeated provision must not overwrite attribution.
8. Donor interval snapshots are intentional historical data, not a stored countdown.
   Keep them; add dynamic remaining days. Use calendar-month addition, unknown -> no estimate,
   and label dates as organizational tracking estimates, never medical clearance.
9. Add absence requests, meeting audience, domain notice audiences, acknowledgements,
   scheduled delivery, event donation linkage, outbox retries and worker leases in later migrations.
10. Many reference text fields permit blank strings. Enforce nonblank identities/contact
    snapshots; strengthen FK indexes, update timestamps and immutable audit behavior.
11. Sensitive audit JSON can duplicate patient/contact data. Log identifiers and changed
    field names by default, never credentials or OCR text. Production uses separate
    migrator/runtime/backup database identities, private buckets and encrypted transport/backups.
12. Reference hard deletes can remove history. Operational APIs deactivate/cancel rather
    than delete. Retention periods require an organizational setting; do not invent a duration.

Cross-table invariants use foreign keys and triggers, not CHECK expressions querying
other tables: [PostgreSQL constraints](https://www.postgresql.org/docs/16/ddl-constraints.html).
Each API operation owns one transaction, following [SQLAlchemy transaction guidance](https://docs.sqlalchemy.org/en/20/core/connections.html).

## Ambiguities resolved conservatively

- Volunteer donor contacts are masked by default. Operational access may be granted
  for assigned/self-joined request work through a scoped policy; joining does not unlock the entire directory.
- One person can have both a user and donor profile, as the supplied schema allows.
- Only Super Admin initiates/approves restoration; require confirmation, audit and pre-restore backup.
- Unspecified interval category stays valid and produces no estimated tracking date.
- Domain Leads update goodies and operational progress; completed donation identity corrections
  need an explicit audited correction workflow, rather than unrestricted donation edits.
- No request approval stage. Upload/OCR preparation records are not valid blood requirements.
- No automatic blood-group compatibility inference or medical eligibility policy is introduced.

## Module boundaries and security

`backend/yrc/core` owns configuration/database/security. `modules/auth` owns sessions
and invitations; `modules/users` owns administration; `modules/access` owns centrally
configured permissions; `modules/audit` owns redacted activity. Subsequent modules own
requests, donors, donations, goodies, files/OCR, notifications, events, meetings,
notices, reports and recovery. APIs call services, services own transactions,
repositories execute SQL; authorization applies before protected operations and
again to scoped entities. Pydantic request/response contracts never return database rows blindly.

Flutter will separate feature presentation, Riverpod controllers, domain models and
HTTP repositories. Volunteer uses bottom navigation; Lead/Coordinator use adaptive
navigation; Admin/Super Admin default to desktop workspaces. Routes are built from
server-returned permissions, with separate role home content. Loading, empty,
validation, retry, unauthorized and expired-session states are mandatory per feature.

## Release gates

No production release until all phases in `docs/checklist.md` pass, including
PostgreSQL integration tests, restore drill, field-level privacy checks, real provider
configuration, Flutter builds and operational acceptance. Foundation completion does
not imply a working blood-donation product.

## Phase 3A implementation

See [the pre-implementation design](phase3a-design.md). Migration 0003 adds
verified asset metadata, immutable verification/identity references, duplicate
slip protection, database ownership/type/OCR correspondence checks and durable OCR
leases. Baselines remain unchanged. Existing upload metadata stays unverified;
operators must reconcile legacy records/duplicate slips before migrating populated
systems. Migration failure must be corrected explicitly, never by marking old
metadata verified or deleting agreed relationships.

Private local storage is implemented; configurable S3 storage requires the optional
`s3` dependency, standard SDK credentials/IAM, encryption and public-access blocking.
No bucket URL, key or raw OCR text is returned to clients. Deployment retention
periods remain an organizational decision, not an invented duration.

The actual selectable OCR engine is Tesseract 5 TSV with Poppler PDF rendering:
[official Tesseract usage](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html).
Default provider is disabled; it records FAILED/NOT_CONFIGURED. Extraction uses
conservative labeled fields, word-confidence lower bounds and user review. It
never invents missing values or declares a valid blood request. SQL leasing and
fenced completion survive worker restarts; no in-memory-only background task.

## Phase 3B — coordination

[Design and transition matrix](phase3b-design.md) explain migration 0004 before
implementation. It adds current-tag lifecycle/version fields while preserving immutable
origin and original work timestamps, typed append-only request_activity, recipient
notification/event linkage and explicit request.participate grants. Baselines 0001–0003
are unchanged. Legacy rows remain; snapshots explicitly mark unknown original actions.

Request-level locks serialize tags, re-tags, removal and self transitions. SQL enforces
state/lifecycle and request/domain/Volunteer activation invariants, while services use
Principal.can/manages_domain and authenticated identities. Activity, notification and
manager audit share the business transaction. Removing a tag leaves actual work intact;
removal retries cannot affect a newer tag generation. Request-specific participation
access requires a current grant, domain and active work, and changes no donor permission.

Notifications are PostgreSQL-only, recipient-scoped and use static non-sensitive text.
Coordination notifications use NOT_REQUIRED for push; external delivery/outbox/credentials
remain future infrastructure. No additional service or Python dependency is introduced.
See [validation evidence and blockers](phase3b-validation.md) before advancing increments.


## Phase 3C — donor and donation operations (renewed local acceptance through 0006)

[Design](phase3c-design.md) extends SQLAlchemy Core services with `donors` and
`donations` modules, registered in the existing FastAPI factory. No framework,
dependency, authentication mechanism or role grant is replaced. The migration
Phase 3C head/readiness requirement was 0006; migrations 0001–0005 remain byte-identical.

`people` remains the identity registry, with one donor profile per person and an
optional independent YRC account. Identity writes acquire a registry advisory lock,
then normalized contact locks and person/profile locks. Ambiguous contacts require
explicit reconciliation; phone equality never merges people. Directory DTOs omit
contacts. Scoped detail access uses donor management, own identity or a matched
request plus the existing sensitive_access policy. Participation adds no directory
permission. Identity reuse during arranged entry requires the supplied complete
identity and an explicit matching reference, without donor.manage.

Request operations lock the request before the match, identity and donation.
Versions reject stale match changes. DONATED is only produced inside the completed
donation transaction; deferred SQL constraints require the corresponding immutable
same-request/same-donor donation at commit. Match activity has its own typed table,
not request_activity participation states. Snapshot/date/type/units/attribution
updates and historical deletion are prohibited at SQL level.

Current interval rules are queried from PostgreSQL. Applied months/category are
snapshotted per donation and never rewritten. Latest tracking estimates use those
historical values with deterministic date/created_at/id ordering and calendar-month
clamping. Directory also exposes the current configured months separately. Estimates
are explicitly organizational tracking, never medical clearance.

Photos reuse private Storage and the existing signature/decoder/pixel/hash checks,
but are classified DONATION_PHOTO and create no OCR job. Only the recorder attaches
one image; scoped managers or recorder retrieve it. Bytes are stored before the
asset/attachment/audit transaction. Explicit transaction handling only permits cleanup
on positively acknowledged rollback before any commit attempt. Failed commit/rollback
acknowledgements, invalidated connections and unknown outcomes retain private bytes;
a separate connection's absence query is never sufficient to delete. Private orphan
reconciliation remains an operator responsibility; no automatic cleanup worker exists.
Goodies operations use a donation lock and conditional update, immutable versioned
events and audit in one transaction. Domain Lead routine grants, Coordinator
monitoring and administrative override grants remain unchanged. Overrides reset
PROVIDED to PENDING with a reason; a separate routine handover is still required.

Migration 0005 adds nullable legacy domain/creator metadata, active/version fields,
retry/match/photo uniqueness, restrictive relationships, immutable event tables,
state guards and deferred event-chain/completion checks. Existing known request
links supply legacy donation domains. Legacy history is labelled LEGACY_SNAPSHOT,
with unknown actor left NULL. Conflicting old relationships/duplicates stop migration
for operator reconciliation; no row is deleted or attributed to an invented actor.
Downgrade uses forward correction or verified recovery. See [validation](phase3c-validation.md).


Migration 0006 corrects an invariant missed by the original 345-test gate: ARRANGED
must identify a different person from the authenticated arranger. The service checks
users.person_id against donor_profiles.person_id before insertion; an additional SQL
trigger independently prevents bypass, without replacing prior donation guards. Old
inconsistent entries stop migration for audited reconciliation. Another post-gate
finding corrected uncertain-commit photo compensation; permanent real PostgreSQL
fault-injection tests cover late commit and lost acknowledgements. Historical 0005
acceptance evidence remains recorded, alongside renewed 0006 acceptance results.


Renewed local acceptance passed 119 unit + 240 PostgreSQL integration = 359 cases,
zero skips, plus fresh base/0005 upgrade paths, real HTTP, Ruff and compilation.
The original 345-case pass is preserved but did not cover the two review findings.
Raw evidence is ignored; curated summaries and the immutable forward migrations
remain version-controlled. There is no automatic private-orphan reconciliation worker.


## Phase 3D delivery architecture

Current migration/readiness head: 0007. An AFTER INSERT notification trigger writes
one outbox event in the originating transaction, including existing request tags.
No business service calls external FCM. The standalone notification worker commits
SKIP LOCKED claims before network I/O, renews leases and fences acknowledgements/
completion. Acknowledged device versions form immutable history. Retries are bounded,
expired final leases become dead letters, and disabled/no-device work is retained.
Token management derives ownership from Principal, rate limits failed attempts,
serializes active-device capacity and never exposes tokens. notifications.ops grants
only safe aggregate health to Super Admin explicitly. Existing grants, including
routine Domain Lead goodies permissions, remain intact. Optional Firebase Admin SDK
loads only for configured FCM; initialization failure retains work as NOT_CONFIGURED.
See phase3d-design.md, API contracts and validation evidence. Live FCM is unverified.

## Phase 3E volunteer administration

Head/readiness0008. user_domains gains lifecycle/version/optional provenance without
rewriting legacy attribution. Active memberships alone populate Principal.domain_ids;
existing request coordination adds active-membership eligibility checks, including a
new independent SQL guard. Deactivation never deletes request work or grants donor
contact access. Membership updates are administrative, explicit-permission operations
using existing account hierarchy policy, not a new provisioning/role mechanism.

One-time availability windows serialize by owner and use SQL overlap guards. Immutable
history and safe audit writes share service transactions. Past/cancelled windows cannot
be rewritten. Own consolidated assignments use bounded UNION queries over authoritative
sources, not duplicated assignment tables. Future sources will be added by their owning
increment. Domain manager summaries never count unrelated domain requests/contact data.

## Phase 3F events and tasks

Readiness/head0009. Existing reference tables gain domain/version/window fields;
legacy unknown domains remain unreconciled and are never fabricated or exposed.
REGISTRATION_CLOSED and assignment CANCELLED are explicit lifecycle refinements.
Request coordination/donations retain their original state types and history tables.
Event/registration/allocation mutations lock event first; shared Volunteer locks
serialize conflicting shifts across events. Task mutations lock task first. SQL guards
protect target identity, membership, capacities, cross-table domain and state transitions.
Append-only event_activity (including registration/allocation events) and task_activity
retain every service transition with safe attribution. Outbox notifications are atomic.
Core operations helpers centralize explicit permission/scope/version checks for new
modules; existing authentication/RBAC architecture is retained. Typed services/routers
minimize directory/report fields; Volunteer task/assignment views remain recipient scoped.

## Phase3G meetings and attendance

Phase3G schema begins at0010 and forward0011 extends existing meeting/attendance tables. Audience configuration
is mutable only in DRAFT; scheduling materializes stable recipients and obligations
with set-based SQL and transactional outbox fanout. Selected-only and combined targeting
have explicit semantics and manager-domain validation. Snapshots are SQL immutable.
Meeting URLs never appear outside recipient/manager detail scope or in notifications.

Attendance managers mark/correct; own-view grants do not permit marking PRESENT.
Versioned corrections require reasons; immutable attendance history is enforced by a
deferred SQL guard. Absence approval locks meeting then request/attendance,creates
EXCUSED and history/outbox/audit in one transaction,and refuses existing attendance.
Consequential meeting corrections retain safe changed-field names,protected reason
and old/new intervals; attendance-bearing intervals cannot be rescheduled. Legacy
unknown meetings remain LEGACY without fabricated audience obligations. Consolidated
assignments gain only own upcoming snapshot meetings. See phase3g design/API/evidence.


Forward0011 closes independently reproduced SQL gaps after0010 was applied:explicit
nonnull decision reasons/interval ends,attendance-bearing interval immutability,and
recipient target/mandatory consistency. Historical snapshots are preserved without
re-evaluating current membership. Existing invalid reason data blocks upgrade for
explicit reconciliation. Readiness now requires0011;0010 remains immutable.

## Phase3H notice board

Head/readiness0012. Existing notices/audience roles gain lifecycle,scope,versions,durable
schedule retries and immutable recipient/ack/history tables. Legacy current access is
explicitly imported as LEGACY_CURRENT_ACCESS,not fabricated original delivery. New
publication uses set-based snapshots and transactional outbox fanout;no-role targeting
continues to select all eligible active users. Selected/domain/role combinations have
explicit semantics,scope validation and SQL snapshot checks. Expiry is enforced on reads
before worker state catches up. Scheduled publisher authority is re-evaluated with
Principal policy at execution;revoked authority blocks retained work visibly.

The independent notification worker also runs bounded SQL schedule/expiry batches.
Parent locks/savepoints make publication retry atomic;safe error codes/backoff and
blocked state prevent silent loss or unbounded invalid-publication retries. No external
network calls occur while publication locks are held. Optional FCM remains separately
configured and unaccepted live. Notice attachments reuse existing validation/private
storage/read-integrity;post-storage database failures retain private orphans. Typed
ack reports/CSV exports minimize identifiers and protect spreadsheet cells.

## Phase3I — reports,audit and controlled recovery

Migration/readiness0013 extends existing audit_logs,backup_runs and restore_logs.
No new permissions:reuse reports.view,audit.view,backup.view and backup.manage with
explicit literal Super Admin recovery guards. Scope flows through Principal.can and
manages_domain;historical unknown audit domains remain global-reader-only. Report
aggregates use SQL,date/domain predicates and bounded safe CSV,not full-table Python
loads or contact exports. Generic audit API returns typed allowlisted metadata and
safe action/entity names. SQL prevents audit/history UPDATE,DELETE and TRUNCATE.

Backup execution is a separate least-privilege process,not an API background task.
Source-reader,metadata-executor,staging-owner and external backup storage credentials
are distinct. Durable SKIP LOCKED jobs use leases,fenced completion,bounded exponential
retries,health,history and audit. Streaming AES256-GCM authenticates private pg_dump
archives;SHA256,size,download/decryption verification precede success. Optional backup
extra keeps core API independent of cryptography tooling. Fixed source/schema and
controlled argv/PGPASSFILE avoid user commands/URLs and password command arguments.

Restore approval is a distinct active Super Admin;SQL enforces source/pre-backup links,
state/version/approval immutability and staging evidence. A verified encrypted
PRE_RESTORE job precedes fixed isolated target restore. Actual pg_restore,known-revision
Alembic upgrade and Uvicorn probes establish STAGED,not production success. Expired
external execution is BLOCKED,not automatically retried. Production cutover is an
operator-controlled deployment procedure with a write fence and recovery plan.

Fresh URL session options are preserved with the mandatory statement timeout so actual
staging probes honor isolated search_path. Native worker grants avoid account-write
privileges for fresh authority checks. Production still requires external ACL/isolation
acceptance;synthetic local/CI roles do not prove that deployment policy.

Backup retention first commits RETIRING,which blocks new restore references,then deletes
only that confirmed object and keeps history. Unknown-commit uploads remain private.
Application-file reconciliation is bounded inventory/dry-run with RETAIN outcomes even
for old unreferenced candidates. No safe quiescence proof means no automatic deletion.
See phase3i-design.md and backup-recovery-runbook.md for state matrices,configuration,
private object handling and deployment limitations.

## Cloudinary public-media extension —0014/0015

An explicit new provider seam is separate from existing private Storage. Only requisition
pages and DONOR_IMAGE assets can use cloudinary,with verified HTTPS metadata and random
purpose-prefixed public IDs. Public URLs are deliberately unauthenticated;this is the
user-authorized visibility change for new Cloudinary media. Private donation evidence,
notices,backups and historical requisitions are unaffected.

Normalized requisition_documents/pages preserve the original source metadata and ordered
one-to-many images,with deferred SQL completeness/ownership/request/OCR checks. The old
requisition_file_id remains the first-page compatibility anchor. Existing records are
backfilled as explicitly private legacy references without automatic disclosure or
invented PDF page counts. Old request timestamps and file identities are preserved.

PyMuPDF(fitz) renders full,rotated/annotated(default200)DPI pages sequentially,with white background
and parser/pixel/byte limits. Cloudinary SDK calls stay inside the injected PublicMedia
adapter. Verified delivered bytes determine asset SHA/size;original source SHA stays at
document level. OCR consumes all pages via the same provider and shared field validator,
combines protected bounded page-marked text and preserves manual recovery/status rules.

Donor image replacement uses existing donor.manage/domain policies,version locks,new
verified asset,immutable attributed history/audit and committed retirement queue. No
contact or role permission is added. Positive rollback may compensate new uploads;
uncertain commits retain objects. File-retirement guards prevent concurrent reuse of
old assets before deletion. A bounded operator command retries known retirements only;
unknown Cloudinary orphans require a write fence/manual review,not a negative query.
Legacy private requisition cleanup now follows the same positive-rollback rule.
Access-log query filtering avoids leaking source filenames/contact searches.

See cloudinary-design.md,cloudinary-operations.md and cloudinary-validation.md for final
contracts,migration/resource limits,configuration and actual evidence. Live Cloudinary
account delivery is deployment acceptance;SDK/unit test adapters do not claim it.

Applied0014 was preserved;0015 adds original JPEG metadata without rewriting existing
PNG resources. Direct JPEG/PNG bytes are uploaded unchanged;only PDF pages are rendered.
Source and delivered checksums must agree. Configurable bounded DPI/page/pixel/dimension
limits preserve existing SQL safety ceilings. New PDFs fail closed without the provider
instead of using original private-PDF uploads. Legacy private originals remain recoverable.
