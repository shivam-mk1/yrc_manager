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
