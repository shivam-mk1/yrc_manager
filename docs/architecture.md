# YRC KIIT architecture and reference review

## Evidence and decisions

Reviewed in full: `app/yrc_kiit_schema.sql`, `app/yrc_kiit_ui_design.md`,
and `app/YRC KIIT UI mockup image.png`. No existing frontend or backend exists.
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
| Documents | Private S3-compatible storage through an adapter | Separate document bytes from SQL; short-lived authorized download links |
| OCR | Asynchronous worker and provider adapter | Keep raw extraction/confidence separate from confirmed request values; manual recovery on OCR failure |
| Notifications | SQL notifications and transactional outbox; FCM adapter | Durable tag notifications and retriable delivery without holding API transactions open |
| Delivery | Containerized API/worker, PostgreSQL; Flutter web/mobile builds | Single backend framework and Flutter frontend |

The initial authentication/database foundation did not include storage or OCR.
Phase 3A adds them as described below; push and Flutter remain future increments.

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
head/readiness requirement is 0006; migrations 0001–0005 remain byte-identical.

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
