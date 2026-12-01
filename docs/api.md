# Foundation API

Base path: `/api/v1`. JSON input; unknown input fields are rejected. Timestamps are
timezone-aware ISO 8601. Successful token/invitation responses must be kept private.
Authenticated requests use `Authorization: Bearer <opaque token>`.
All responses include `Cache-Control: no-store`. Validation errors omit submitted
values so passwords and invitation tokens are not reflected.

| Method/path | Authorization | Behavior |
| --- | --- | --- |
| `POST /auth/login` | Email/password | Return session token and expiry; account-scoped durable attempt limit |
| `POST /auth/logout` | Active session | Revoke this session, return 204 |
| `GET /auth/me` | Active session | Identity, role, current explicit grants and active domain memberships |
| `POST /auth/invitations` | `users.manage` + assignable role | Return invitation token once; revoke superseded pending invitation |
| `POST /auth/invitations/accept` | Valid invitation token | Atomically create member and membership; consume token |
| `GET /users?limit=25&offset=0` | `users.manage` | Bounded administrative user list |
| `PATCH /users/{uuid}` | `users.manage` + hierarchy/role policy | Change active status/role; revoke sessions and issued pending invitations |
| `GET /roles` | `users.manage` | Explicit role permission matrix |
| `PUT /roles/{id}/permissions` | Super Admin + `permissions.manage` | Replace grants with a recorded reason; protect system authority |
| `GET /domains` | Active session | Active domains for selection |
| `GET /audit?limit=25&before_id=123` | `audit.view` | Identifier-based administrative audit entries, cursor pagination |

Login body:

```json
{"email":"member@example.org","password":"your private password"}
```

Invitation creation body:

```json
{"email":"new.member@example.org","role":"Volunteer","domain_id":"<domain UUID>"}
```

Invitation acceptance body:

```json
{
  "token":"<single-use invitation token>",
  "password":"<at least 12 characters>",
  "full_name":"Member name",
  "phone":"+919999999999",
  "is_student":true,
  "roll_number":"123456"
}
```

Roll number is required for students. Omit it for non-students. Role and login email
are taken from the invitation, never from acceptance input. Recheck issuer active
status, current grants and domain status at consumption. Reusing an accepted token
returns 400. Accepting an invitation does not automatically authenticate the member.

User updates accept `role`, `is_active` or both. No administrator can alter their
own role/active status through this endpoint. YRC Admin can manage lower roles;
only Super Admin can provision YRC Admin/Super Admin. Existing sessions and issued
pending invites are revoked whenever role or active status changes.

Permission replacement body: `{"permissions":["request.view"],"reason":"Policy review"}`.
Unknown/duplicate keys fail. System role grants are protected against lockout;
`backup.manage` and `permissions.manage` remain reserved to Super Admin. Changing
grants affects subsequent API requests without requiring sign-in again.

Status codes: 400 invalid invite; 401 invalid credentials/session; 403 denied;
404 missing entity; 409 conflicting record; 422 invalid input; 429 throttled;
503 temporarily unavailable database. Errors do not include SQL or credentials.

Infrastructure probes (outside `/api/v1`): `GET /health/live` returns process
liveness only. `GET /health/ready` runs `SELECT 1` and checks that `alembic_version`
contains exactly the API-supported revision (now `0013`). It returns 200 with
`{"status":"ready"}` only after both checks succeed. Connection errors, missing
migration tables and an unsupported revision return 503 with a generic status;
credentials, database errors and revision details are not exposed. Probe behavior
was verified for foundation revision 0002 in the supplied successful CI run;
Phase3A/3B/3C subsequently passed accepted baseline CI46365600188 through0006.
New Phase3D–3I modules and local evidence are documented below;their exact-SHA remote
CI remains pending authorized delivery. OpenAPI is generated only from implemented
routes when local documentation is enabled.

# Phase 3A — private requisitions, OCR and blood requests

These Phase 3A routes passed CI run 46135594486 (126 tests, zero skipped).
Base path remains `/api/v1`; authentication is unchanged.

| Method/path | Required authorization | Response |
| --- | --- | --- |
| `POST /files/requisitions?filename=slip.pdf` | Any active authenticated member | 201 verified asset metadata and durable OCR ID |
| `GET /files/{asset_id}/content` | Uploader, or scoped sensitive access to linked request | 200 attachment, no-store, integrity checked |
| `GET /ocr/{extraction_id}` | Original uploader | 200 status, extracted fields, confidence; never raw text |
| `POST /requests` | Any active member with `request.create`; active target domain | 201 reviewed request, immediately OPEN |
| `GET /requests` | `request.view` | 200 paginated minimized summaries |
| `GET /requests/{request_id}` | `request.view` | 200 minimized or scoped sensitive details |
| `GET /requests/{request_id}/history` | `request.view` | 200 safe status-history events |

## Upload and OCR review

Upload a **raw binary body**, not multipart. `filename` must have an allowed extension
and no path separators/control characters. `Content-Type` must match the extension;
the backend independently checks signatures and complete parser decoding:

```bash
curl -X POST 'http://localhost:8000/api/v1/files/requisitions?filename=slip.pdf' \
  -H 'Authorization: Bearer <session>' -H 'Content-Type: application/pdf' \
  --data-binary @slip.pdf
```

Supported: PDF (`.pdf`), PNG (`.png`), JPEG (`.jpg`/`.jpeg`). Default max size 10 MiB,
configurable with `YRC_UPLOAD_MAX_BYTES` up to 25 MiB. Max PDF pages 10; max image
pixels 16 million. Encrypted, malformed and active PDF documents (scripts/actions,
forms/embedded files) are rejected. This validation is not a general antivirus claim.

Example response (UUIDs/checksum abbreviated for readability):

```json
{
  "id": "<file UUID>", "mime_type": "application/pdf", "size_bytes": 12345,
  "sha256": "<64 lowercase hex characters>", "verified_at": "2026-11-28T10:00:00Z",
  "asset_type": "REQUISITION_SLIP", "ocr_extraction_id": "<extraction UUID>",
  "ocr_status": "QUEUED"
}
```

Bytes are stored privately before metadata commits. Asset, OCR job and audit entry
commit together. Duplicate verified requisitions by the same uploader return 409.
No request exists merely because a file or OCR row exists. Poll `GET /ocr/{id}`:

```json
{
  "id": "<extraction UUID>", "file_asset_id": "<file UUID>",
  "processing_status": "PARTIAL", "engine_name": "tesseract-5",
  "extracted_fields": {"patient_name": "Extracted name", "required_blood_group": "B+"},
  "field_confidence": {"patient_name": 0.72, "required_blood_group": 0.72},
  "error_message": null, "processed_at": "2026-11-28T10:00:05Z"
}
```

Statuses: QUEUED, PROCESSING, SUCCEEDED, PARTIAL, FAILED. Error codes include
NOT_CONFIGURED, EXTRACTION_FAILED, NO_SUPPORTED_FIELDS and LEASE_EXHAUSTED.
Raw text, lease tokens, storage keys and provider exception messages are omitted.
Extracted fields may also include component_type, units_required, hospital_name,
hospital_address, required_by, attendant_name and attendant_phone. Invalid,
ambiguous or unavailable values are omitted; confidence ranges from 0 to 1.
The Tesseract adapter uses conservative confidence lower bounds, not calibrated
medical or identity certainty. Every value must be reviewed.

## Submit confirmed or manually corrected fields

`POST /requests` is both creation and final manual-review submission. It accepts:

```json
{
  "requisition_file_id": "<owned verified file UUID>",
  "ocr_extraction_id": "<extraction UUID for that file>",
  "domain_id": "<active domain UUID>",
  "patient_name": "Manually confirmed name", "required_blood_group": "B+",
  "component_type": "RDP", "units_required": "2.00", "hospital_name": "Hospital",
  "hospital_address": "Optional address", "required_by": "2026-11-28T18:00:00+05:30",
  "attendant_name": "Optional name", "attendant_phone": "+919999999999",
  "additional_notes": "Optional operational note"
}
```

The two asset/extraction IDs, domain, patient name, blood group, component, positive
units (max 999.99, two decimal places) and hospital name are required. Remaining
fields are optional. Supplied timestamps must include a timezone. Groups are
A+/A-/B+/B-/AB+/AB-/O+/O-; components WHOLE_BLOOD/RDP/SDP/OTHER. Unknown fields
(including creator/status) are rejected. Identity fields cannot be blank.

The server checks owned verified REQUISITION_SLIP metadata, stored-byte integrity,
active target domain and OCR/file correspondence. Creation has no domain-membership
gate beyond request.create; domain scope restricts management/sensitive access.
Failed, partial or still-pending
OCR does not block a fully entered manual submission. Stored extraction data is
not overwritten by confirmed fields. A single slip can back only one request;
repeat submissions return 409. No administrative approval/verification status exists.

201 response contains the summary fields below, `sensitive_access: true`, patient
and optional contact/address/notes, requisition/extraction IDs and server-controlled
creator UUID. It also records an initial OPEN history event transactionally. A
storage/history/database failure cannot leave a partially committed valid request.

## Summaries, details, history and privacy

`GET /requests?limit=25&offset=0&blood_group=B%2B&status=OPEN&hospital=KIMS`
returns `{"items":[...],"limit":25,"offset":0}`; limits 1–100, offset >= 0.
Filters combine; hospital uses a case-insensitive substring. Status accepts only
OPEN, IN_PROGRESS, PARTIALLY_FULFILLED, FULFILLED, CANCELLED or EXPIRED. This phase
adds no status-mutation/fulfillment endpoint.

Summary fields: id, request_code, domain_id, required_blood_group, component_type,
units_required, hospital_name, required_by, status, created_at. Patient name,
contacts, address, notes, creator identity and document/OCR IDs are excluded.
No patient-name/contact search is provided to summary-only viewers.

Details always include `sensitive_access`. Sensitive fields are present only for
the creator or a `request.manage` holder managing that domain. Domain Leads are
scoped to their domains; Coordinator/Admin grants can support cross-domain scope.
The authorization seam also recognizes existing active participation in **that
specific request**, without unlocking other requests or a donor directory. Phase
3B join/tag endpoints are described below. Original uploaders can access their own
prepared documents before submission. Unauthorized document/OCR identifiers
return 404 to avoid confirming sensitive objects exist.

History: `{"items":[{"old_status":null,"new_status":"OPEN","changed_at":"..."}]}`.
Internal free-text change notes are not exposed to summary-only members.
Downloads are attachments with no-store, nosniff and sandbox CSP; storage paths
and publicly accessible URLs are never returned.

Errors: 401 missing/expired session; 403 absent permission; 404 missing
or unauthorized owned file/document/OCR; 409 duplicate/conflicting record; 413 size
limit; 415 unsupported extension/MIME; 422 malformed/unsafe bytes, incomplete fields,
wrong asset classification or OCR mismatch; 503 unavailable storage or byte-integrity
failure. Existing database-error handling remains unchanged.

# Phase 3B — volunteer coordination and in-app notifications

Migration head: 0004. These routes are implemented; expanded PostgreSQL/CI acceptance
was historically pending;Phase3B regressions subsequently passed accepted CI46365600188.
All routes require an active authenticated account. No external push
service, donor matching, donation completion or goodies operation is added.

| Method/path (under `/api/v1`) | Authorization | Result |
| --- | --- | --- |
| `POST /requests/{id}/tags` | request.view + request.manage + request.tag_volunteers, managed domain | 201 current participation/tag generation |
| `DELETE /requests/{id}/tags/{volunteer_id}?tag_version=1` | Same manager permissions/scope | 204 tag removed, work retained |
| `GET /requests/{id}/participants` | request.view + request.manage, managed domain | 200 typed participant page |
| `POST /requests/{id}/participation` | Volunteer + request.view + request.participate, request-domain membership | 201 independent join/rejoin |
| `GET /requests/{id}/participation` | Same self permissions/domain | 200 own row; 404 if never joined/tagged |
| `PATCH /requests/{id}/participation` | Same self permissions/domain | 200 controlled own transition |
| `GET /requests/{id}/activity` | Scoped manager or active permitted participant | 200 cursor-paginated safe activity |
| `GET /notifications` | Authenticated recipient | 200 own inbox page |
| `GET /notifications/unread-count` | Authenticated recipient | 200 own unread count |
| `GET /notifications/{id}` | Authenticated recipient | 200 own notification; other recipients get 404 |
| `PATCH /notifications/{id}/read` | Authenticated recipient | 200 own notification, idempotent first-read time |

`request.participate` is explicitly granted to Volunteer by migration 0004. No
hierarchy inheritance or donor-directory grant is added. Managers keep their configured
explicit permissions and Principal.manages_domain scope. Domain Leads manage their
own domains; Coordinator/YRC Admin/Super Admin must still hold each required grant.
Tag targets must be active Volunteer accounts with user_domains membership in the
request domain. Invalid targets return 422; out-of-scope requests return 404.

## Tagging and current assignment state

POST body: `{"volunteer_user_id":"<Volunteer UUID>","expected_tag_version":0}`.
Expected generation defaults to zero for an initial tag; re-tagging must supply
the current generation. A stale POST returns 409 even after removal, preventing
an old retry from reassigning/notifying the member. Client tagger/actor/status
fields are rejected. The authenticated manager supplies attribution. A new tag
creates exactly one row/event/notification. Tagging an already active assignment
returns 409 and changes nothing. All mutation requests require an active domain
and status OPEN, IN_PROGRESS or PARTIALLY_FULFILLED; terminal requests return 409.

Participant response fields: id, request_id, volunteer_user_id,
participation_source, participation_status, tagged_by_user_id, tag_active,
current_tagged_by_user_id, tag_assigned_at, tag_removed_at, tag_removed_by_user_id,
tag_version, version, created_at, updated_at. Only identifiers/state are returned;
there are no member contact/profile fields in this contract.

`participation_source` and `tagged_by_user_id` describe immutable origin. A self-joined
volunteer later tagged retains SELF_JOINED/null original tagger; use tag_active and
the current-tag fields for assignment display. Each new tag generation increments
tag_version. A DELETE must supply the generation it intends to remove. A stale
removal or duplicate removal returns 409, protecting later reassignments.

Removing a tag preserves participation_status and prior work. ACKNOWLEDGED,
WORKING and DONOR_FOUND remain active participation after removal. A removed tag
is absent from `GET .../participants?active_tags_only=true`. The manager list also
accepts limit 1–100 and offset >=0; default limit 25/offset 0 includes historical rows.
Rows are never deleted. Re-tagging unavailable/withdrawn participation resets its
current status to NOTIFIED and requires a fresh response; re-tagging current work
preserves its work status. Original attribution stays in the row and activity feed.

## Independent participation and own transitions

Self-join POST body is `{}`. It never accepts a target identity or requires a tag.
A new row starts SELF_JOINED/WORKING. A previously untagged NOTIFIED, UNAVAILABLE or
WITHDRAWN row can rejoin as WORKING without changing its original source. Duplicate
active join returns 409. An active pending tag must first be acknowledged or declined.

Own PATCH body: `{"status":"ACKNOWLEDGED","version":1}`. Version is the latest
row version returned by the API; every mutation (including manager tag changes)
increments it. Stale versions and identical updates return 409. Other impossible
transitions return 422. Allowed transitions:

| Current | Allowed own PATCH targets |
| --- | --- |
| NOTIFIED with active tag | ACKNOWLEDGED, UNAVAILABLE |
| ACKNOWLEDGED | WORKING, UNAVAILABLE, WITHDRAWN |
| WORKING | DONOR_FOUND, WITHDRAWN |
| DONOR_FOUND | WORKING, WITHDRAWN |
| UNAVAILABLE/WITHDRAWN | Rejoin through POST, or respond after a new tag |
| DONE | No updates/rejoin/re-tag in this increment |

Decline (UNAVAILABLE) and withdrawal deactivate any current tag with self-attribution.
They do not send a notification to the member about their own action. Donor-found
is solely reported progress; no matching/donation row or DONE state is created.
Managers tag/remove/list; they cannot report another volunteer's own work status
through PATCH. Existing DONE records survive migration but new DONE reports are rejected.

The sensitive-access seam requires request.view, request.participate, current
Volunteer/domain scope and ACKNOWLEDGED/WORKING/DONOR_FOUND for participation-based
access while the request remains eligible. Terminal requests, NOTIFIED,
declined/withdrawn/DONE or a historical row alone never grant it.
Creator/authorized manager access from Phase 3A is preserved independently. Joining
request A gives no access to request B's contacts/documents and changes no donor grants.

## Safe activity and transaction semantics

`GET .../activity?limit=25&before_id=123` returns
`{"items":[...],"next_before_id":123}` (null when the fetched page is shorter than
limit). Managers see the scoped request timeline; participants require active
participation in that specific request. A pending tag alone does not grant feed access.
Each item contains id, request_id, actor_user_id, participant_id, participant_user_id,
event_type, old_status, new_status, tag_version and created_at. No free-text/JSON metadata
is accepted or stored in this table. Events: TAGGED, TAG_REMOVED, JOINED, ACKNOWLEDGED,
DECLINED, WORK_STARTED, DONOR_FOUND, WITHDRAWN, plus migration-only LEGACY_SNAPSHOT.
Snapshots have null actor and do not invent earlier transitions. Existing request
status history remains available separately.

Request locks serialize mutations. SQL constraints/triggers enforce valid work/tag
states and request/participant linkage. Activity UPDATE/DELETE/TRUNCATE and participant
DELETE/TRUNCATE are prohibited. Business change, activity, notification and significant
manager audit commit together; any failure rolls them all back. No notification is
emitted for a failed/duplicate action. Sensitive fields never enter these events/audits.

## In-app notification semantics

Tagging creates one REQUEST_TAGGED notification; removing an active tag creates one
REQUEST_TAG_REMOVED notification. Static text identifies only an assignment action;
reference_type BLOOD_REQUEST and reference_id carry the request UUID. A unique activity
FK prevents duplicate event notifications. Re-tagging after removal is a new event
and legitimately creates one new notification. Coordination push_status is
NOT_REQUIRED, not SENT; no push delivery or retry infrastructure exists here.

Inbox query: limit 1–100 (default 25), offset >=0, optional unread_only=true. Response:
`{"items":[...],"limit":25,"offset":0}`. Notification fields: id, notification_type,
title, body, reference_type, reference_id, created_at, read_at, push_status. No recipient
selection parameter is accepted. Unread count: `{"unread_count":2}`. Mark-read uses
the first read timestamp on retries and cannot modify another recipient's record.

Errors: 401 unauthenticated/inactive/expired session; 403 missing permissions or
non-Volunteer self operation; 404 missing/out-of-scope request, participation, activity
or notification; 409 terminal request, duplicate action, stale row/tag version;
422 invalid target/body/transition or invalid pagination. SQL integrity conflicts
retain the existing generic 409 handler. Storage/OCR/API error handling is unchanged.

## Phase 3C — donors, matches, completed donations and goodies

Renewed local acceptance passed after review: 359 tests, zero skips, fresh/upgrade migration 0006
and actual HTTP checks. See `phase3c-validation.md` for historical evidence; remote CI subsequently passed in run 46365600188. Prefix every path below with `/api/v1`. All require an active,
unexpired authenticated session. UUIDs in examples are placeholders, not records.
All bodies forbid extra fields. Attribution IDs cannot be supplied by clients.
List queries use `limit` 1–100 (default 25), `offset` >=0 and deterministic ordering.
Pages contain `items`, `limit`, `offset`; history endpoints return bounded arrays.

### Donor contracts and privacy

`POST /donors` (201): requires `donor.manage` and manages_domain(domain_id).

```json
{
  "domain_id": "<uuid>",
  "full_name": "Synthetic Donor",
  "email": "synthetic@example.org",
  "phone": "+919999000011",
  "is_student": false,
  "blood_group": "B+",
  "interval_category": "UNSPECIFIED"
}
```

Optional `person_id` explicitly reuses an existing person's complete matching
identity. Without this reference, existing normalized email/phone/student roll
candidates return 409 for reconciliation. No automatic phone-based merging occurs.
All identity fields shown are mandatory. Student roll_number is required and
nonblank; non-student roll_number is optional/cleared. Identity text rejects control characters. Email is lowercase/trimmed;
phone accepts digits and an optional leading +, stripping spaces/parentheses/hyphens.
Blood groups: A+, A-, B+, B-, AB+, AB-, O+, O-. Interval categories: MALE, FEMALE,
UNSPECIFIED; never inferred. Create returns DonorSummary, with no contact fields.

| Method/path | Permission and scope | Contract |
|---|---|---|
| GET /donors | donor.view | Page of DonorSummary; name, blood_group, interval_category filters; optional exact contact lookup requires donor.manage and managed profile domain |
| GET /donors/{id} | donor.view plus own person, scoped donor.manage, or matched request + sensitive_access | DonorDetail; optional request_id for request-specific access |
| PATCH /donors/{id} | donor.manage + profile domain | Complete identity body plus version >=1 and optional is_active (default true); DonorDetail |
| GET /donors/{id}/donations | Same donor access policy | DonationSummary page; optional request_id limits history to that request when access is participation-only |

DonorSummary: id, full_name, blood_group, interval_category, is_student, is_active,
configured_interval_months, last_donation_date, days_since_last_donation,
interval_months, estimated_next_date, estimate_available, remaining_days,
tracking_label. DonorDetail adds person_id, email, phone, roll_number, version.
Directory responses never contain contacts, roll numbers or person IDs. Joining
one request never opens unrelated donors or their history. An out-of-scope donor
returns generic 404. Linked YRC identity edits additionally require users.manage;
profile blood/category updates alone do not require user administration. Deactivation
keeps existing history and excludes the profile from ordinary directory/matching.
No hard-delete endpoint exists.

configured_interval_months describes the currently active profile rule. interval_months
and estimated_next_date derive from the latest recorded donation's applied snapshot,
including after later profile/rule changes. No history yields no current estimate;
UNSPECIFIED snapshots yield no date. Dates add calendar months and clamp month ends.
Elapsed/remaining days are computed on each read using the Asia/Kolkata date.
tracking_label always states: **Organizational donation tracking estimate — not
medical eligibility or clearance.** Blood-bank/medical personnel decide eligibility.

### Request donor matches

All match endpoints require request.view + request.manage + request.matches.manage,
plus manages_domain(request.domain_id). Mutation requires OPEN, IN_PROGRESS or
PARTIALLY_FULFILLED; terminal requests return 409. Volunteers do not receive manager
permissions merely by joining. No blood-group compatibility decision is made.

| Method/path | Body | Response |
|---|---|---|
| POST /requests/{request_id}/matches | {donor_profile_id: UUID} | 201 Match |
| GET /requests/{request_id}/matches | pagination query | Match page |
| PATCH /requests/{request_id}/matches/{match_id} | {status: string, version: integer} | Match |
| GET /requests/{request_id}/matches/{match_id}/history | pagination query | MatchEvent array |

Match: id, request_id, donor_profile_id, arranged_by_user_id (session actor),
match_status, version, created_at, required_blood_group, donor_blood_group.
MatchEvent: id, match_id, request_id, actor_user_id, event_type, old_status,
new_status, version, created_at. Neither includes donor/patient contacts.

| Current | Allowed next |
|---|---|
| IDENTIFIED | CONTACTED, DECLINED, WITHDRAWN |
| CONTACTED | CONFIRMED, DECLINED, WITHDRAWN |
| CONFIRMED | DECLINED, WITHDRAWN; DONATED only via donation creation |
| DONATED, DECLINED, WITHDRAWN | Terminal |

PATCH never accepts DONATED/IDENTIFIED. Impossible transitions are 422; stale or
same-state retries are 409. Active request/donor duplicates are 409. A new match may
be created after a prior DECLINED/WITHDRAWN match; the old match/history remains.
Match events and audit commit with the business operation.

### Completed donations

`POST /donations` (201) requires donation.record. No donor.manage grant is required
for either permitted SELF or ARRANGED recording. Example SELF body:

```json
{
  "idempotency_key": "<new uuid per recording>",
  "donation_type": "SELF",
  "donation_date": "2024-01-31",
  "units_donated": "1",
  "domain_id": "<active member domain uuid>",
  "self_profile": {"blood_group": "B+", "interval_category": "MALE"}
}
```

SELF derives the person/user from the session. self_profile is required when no
profile exists; otherwise optional (explicit supplied values update the future
profile). Client donor/person/user attribution IDs and donor identity are rejected.
The authoritative account identity supplies snapshots. Incomplete account identity
returns 422 for profile correction rather than silently inventing values.

ARRANGED replaces self_profile with `donor`, using the complete mandatory donor
identity contract above; optional donor_profile_id or person_id can explicitly reuse
an exact matching existing identity. Unknown/mismatching donor references return
404; ambiguous unreferenced contacts return 409. The session actor is both arranger
and recorder; self_donor_user_id is NULL. ARRANGED requires a different person from
the arranger: equality of users.person_id and donor_profiles.person_id is rejected
with 422 before insertion. Names, emails and phone numbers do not determine this
restriction. SELF remains the flow for the authenticated member's own donation. This flow grants no general donor editing.

Optional request_id requires existing request-specific sensitive_access. An optional
request_donor_match_id requires that request, a CONFIRMED match and the same donor.
Without request_id, domain_id must identify an active member/managed domain. With a
request, its domain is authoritative; a conflicting domain_id is 422. Donation date
cannot be future (organization date); retrospective entries are allowed. Units must
be positive, <=999.99, at most two fractional digits. Duplicate recorder/idempotency
key returns 409 without another donation. No scheduled/matched/contacted donor is
counted as completed. Missing active interval configuration returns 503 and rolls
back all profile/donation changes.

Insertion snapshots stored donor identity and the active rule months/category.
For match-linked completion, donation, DONATED transition, typed match history,
initial PENDING goodies event and audit commit atomically. Deferred SQL constraints
check same donor/request and one completed donation per match. No standalone DONATED
update can commit without its donation. No automatic request fulfillment or medical
suitability decision is made from donor matches.

| Method/path | Scope | Response |
|---|---|---|
| GET /donations | Recorder/self user or scoped donor.manage or scoped request.manage + request.view | DonationSummary page |
| GET /donations/{id} | Same row-level scope | DonationDetail; contact retrieval audited |
| GET /donations/{id}/history | Same scope or scoped goodies.view | GoodiesEvent array; correction reason hidden without goodies.view |

DonationSummary: id, donor_profile_id, domain_id (nullable for unknown legacy scope),
request_id, donation_date, donation_type, units_donated, blood_group_snapshot,
interval_category_snapshot, interval_months_applied, estimated_next_date,
tracking_label, goodies_status. Goodies status is included for the recorder/self
user or scoped goodies.view; otherwise NULL. DonationDetail adds donor_name_snapshot,
email_snapshot, phone_snapshot, is_student_snapshot, roll_number_snapshot,
recorded_by_user_id, arranged_by_user_id, self_donor_user_id, request_donor_match_id,
photo_file_id, goodies_version. No unrestricted edit/delete endpoint exists.
History currently contains versioned goodies events; creation/photo operations are
also recorded in the existing restricted system audit API.

### Optional donation photographs

`POST /donations/{id}/photo?filename=photo.png` (201) accepts raw image bytes with
matching Content-Type image/png or image/jpeg; no multipart or requisition API reuse.
Requires donation.record and session recorder ownership. Response:
`{"photo_file_id":"<uuid>"}`. Only one attachment is permitted; replacement/retry
returns 409. A donation with no photograph remains valid. No OCR job is created.

`GET /files/donation-photos/{asset_id}/content` requires recorder ownership or scoped
donor.manage or scoped request.manage + request.view. request.view alone is
insufficient. Missing/inaccessible assets return 404. Success is an audited private
attachment with no-store/nosniff/security headers; no storage key/URL is returned.

Upload validates extension, MIME, signature, image format/decoding and <=16,000,000
pixels. The existing YRC_UPLOAD_MAX_BYTES applies (default 10 MiB, maximum 25 MiB).
Malformed/decompression-bomb images are 422; MIME/type mismatch 415; size overflow
413. SHA-256 and size are checked on retrieval; missing/corrupt private objects
return 503. After database writes, synchronous deletion is allowed only when rollback
is positively acknowledged before any commit attempt on a non-invalidated connection.
A commit attempt with an error always retains the private object, as do uncertain
rollbacks and invalidated connections. A fresh connection returning no row never
justifies deletion. Storage failure before database writes may clean the unused key.
Retained private orphans have no public URL or automatic cleanup worker. Operator
reconciliation must establish transaction completion and lack of references; this
API does not claim automatic orphan removal.

### Goodies

| Method/path | Permissions and scope | Body/response |
|---|---|---|
| GET /goodies | goodies.view + managed donation domain | status/donor_id/blood_group/donation_date and pagination filters; {items:[DonationSummary], pending, provided, limit, offset} |
| POST /donations/{id}/goodies/provided | goodies.view + goodies.mark_provided + managed domain | No body; GoodiesEvent |
| POST /donations/{id}/goodies/override | goodies.view + goodies.override + managed domain | {status:"PENDING", version:2, reason:"Meaningful correction reason"}; GoodiesEvent |

Counts apply donor/group/date/scope filters and ignore the status page filter.
Queue/history expose no unrestricted donor contacts. Routine provision conditionally
changes PENDING -> PROVIDED, setting the session actor/timestamp. Duplicate provision
returns 409 and preserves the original attribution. Default Domain Lead can perform
routine distribution. Coordinator can monitor only; YRC Admin/Super Admin monitor
and override but have no default routine provision grant. Volunteer has no default
monitoring/distribution grant. No role grant changes are introduced by 0005 or 0006.

Overrides only reset PROVIDED -> PENDING, with the current goodies_version and a
trimmed 8–500 character reason. They cannot serve as ordinary handover. The immutable
event preserves previous provider/timestamp/reason; current attribution clears on
reset. A later separate permitted routine handover creates another event. No prior
event is rewritten. Inaccessible domain returns 404, missing grant 403, stale/duplicate
state 409, malformed/missing reason or attempted PROVIDED override 422.

GoodiesEvent: id, donation_id, actor_user_id, event_type, old_status, new_status,
previous_provider_id, previous_provided_at, provider_id, provided_at, reason,
version, created_at. LEGACY_SNAPSHOT explicitly marks unknown historical actor.
All goodies state/event/audit writes share one transaction. SQL guards prevent
UPDATE/DELETE/TRUNCATE of match/goodies histories and inconsistent event chains.

Common errors retain the existing safe handlers: 401 session, 403 missing grant,
404 nonexistent/out-of-scope resource, 409 database conflict/duplicate/version,
422 invalid body or semantic transition, 503 unavailable storage/rule configuration.
No internal SQL, storage path, contact data or raw exception appears in error bodies.


Migration 0006 additionally rejects same-person ARRANGED insertion/identity-column
updates at SQL level (SQLSTATE 23514), preserving all earlier donation guards. Existing
inconsistent records stop migration for audited reconciliation. The original 345-test
0005 run is historical; renewed acceptance includes 14 permanent integration regressions.


## Phase 3D — durable delivery and own devices

All paths use `/api/v1`. Existing recipient-scoped inbox routes retain their contracts.
Every newly committed notification has one durable outbox row. Legacy inbox rows
are preserved without replay. In-app delivery does not require an external provider.

| Method/path | Authorization | Contract |
|---|---|---|
| POST /devices | active authenticated member, own identity | `{token:secret string (20..4096 printable non-space ASCII), platform:ANDROID/IOS/WEB}`; 201 Device |
| GET /devices | own records only | limit 1..100/default25, offset>=0; `{items:[Device],limit,offset}` |
| DELETE /devices/{id} | own device only | 204 deactivation; idempotent for an already inactive own record; 404 other/missing |
| GET /notifications/delivery-health | explicit notifications.ops (Super Admin default) | `{states:{status:count},oldest_due_at:timestamp|null}`; no tokens or content |

Device: `{id,platform,is_active,last_seen_at}`. Tokens/hashes never appear in responses.
Ownership is immutable: another member registering an existing token receives 409.
Active-device cap defaults to 10 (409); durable per-user registration limit defaults
to 20 attempts/10 minutes, including unsuccessful conflicts (429). Invalid contracts
return 422; inactive/expired sessions use existing 401 behavior. No client actor IDs.

Outbox states: PENDING -> LEASED -> DELIVERED, RETRY (bounded exponential delay),
or DEAD at the configured attempt limit. Expired leases are recoverable; completions
are fenced by lease token and expiry. DISABLED preserves work for absent/disabled
providers, inactive recipients or absent valid devices. It is never evidence of
external delivery. Push uses generic static content plus notification UUID only.
Device-level acknowledgement reduces retry duplication; acknowledgement loss may
still duplicate external delivery. No live FCM delivery has been accepted.

## Phase 3E — volunteer administration and self-service

Prefix `/api/v1`; active session required. Directory rows contain member UUID, name,
role, account/membership active flags, membership version and domain-safe assignment
counts. Email, phone and credentials are omitted. List contracts always include
items/limit/offset, with limit1..100/default25 and offset>=0.

| Method/path | Permission/scope | Input/output |
|---|---|---|
| GET /volunteers | volunteers.view + managed domain | required domain_id; search, is_active, membership_active, pagination; MemberPage with active/inactive counts |
| GET /volunteers/{user_id} | same domain scope | required domain_id; Member or404 |
| PUT /volunteers/{user_id}/memberships/{domain_id} | volunteers.membership.manage + users.manage + existing account-management policy, managed active domain | `{is_active:boolean,version:>=0}`; Member, version0 for absent membership |
| GET /me/availability | volunteers.availability.own; Volunteer only | own past/future windows, including cancellations; WindowPage |
| POST /me/availability | same self permission | `{starts_at,ends_at,status:AVAILABLE/UNAVAILABLE}`; 201 Window |
| PATCH /me/availability/{id} | same, owner only | `{starts_at,ends_at,status:AVAILABLE/UNAVAILABLE/CANCELLED,version}`; Window |
| GET /volunteers/{id}/availability | volunteers.availability.view + managed domain | required domain_id, pagination; WindowPage |
| GET /me/assignments | assignments.own | pagination, optional aware starts_at/ends_at overlap filters; AssignmentPage |

Window: id, aware starts_at/ends_at, status, version, created_at, updated_at. End must
follow start. Future windows may change by expected version; past/cancelled windows
are immutable. Adjacent windows are allowed; overlapping noncancelled windows return409.
Unknown/other-owner resources return404; insufficient permission403; invalid/naive
intervals or client owner/role fields422; stale versions409. No hard deletion.

Membership management defaults to YRC Admin/Super Admin, never Domain Lead/Coordinator.
Manager views default to those four non-Volunteer roles. Availability self-management
defaults to Volunteer; own consolidated assignments to all roles. Grants are explicit.
Deactivation preserves work/history and removes membership from active Principal
scope; new tags/joins/reactivations require active membership in application and SQL.
Legacy membership timestamps/actors remain unknown, never fabricated by migration0008.
Assignment sources currently include own request participation and task assignments;
future event allocations and meeting audience obligations are added by their increments.
Request titles are generic and contain no patient data. Task counts include scoped task assignments after Phase3F; unknown legacy domains
remain excluded.

## Phase 3F — events, camps, allocations and tasks

Prefix `/api/v1`. Every route requires an active session. Lists use limit1..100
(default25)/offset>=0 and `{items,limit,offset}`. All mutations derive the actor from
the session; no caller may choose recording/assigning attribution. Expected versions
return409 on stale writes; invalid transitions422; insufficient permission403;
out-of-scope/missing resources404. Cancellation requires a trimmed reason>=8 characters.

| Method/path | Permission/scope | Body/response |
|---|---|---|
| POST /events | events.manage + managed domain | EventCreate ->201 Event |
| GET /events | events.view + domain membership or permitted manager | required domain_id; status, aware starts_at/ends_at, pagination ->EventPage |
| GET /events/{id} | same read scope | Event |
| PATCH /events/{id} | events.manage + scope | EventFields +version ->Event |
| POST /events/{id}/state | same manager | `{status,version,reason?}` ->Event |
| POST /events/{id}/registrations | events.register (own Volunteer) or events.manage | `{registration_type:VOLUNTEER/DONOR,user_id?,donor_profile_id?}` ->201 Registration |
| GET /events/{id}/registrations | scoped events.view; own only unless scoped manager | RegistrationPage |
| PATCH /events/{id}/registrations/{registration_id} | events.manage or events.register for own cancellation | `{status,version}` ->Registration |
| POST /events/{id}/allocations | events.manage + scope | `{registration_id,responsibility,starts_at,ends_at}` ->201 Allocation |
| GET /events/{id}/allocations | scoped events.view; own only unless scoped manager | AllocationPage |
| PATCH /events/{id}/allocations/{allocation_id} | scoped events.manage or events.allocations.respond for own | `{status,version}` ->Allocation |
| GET /events/{id}/history | events.manage + scope | EventActivityPage |
| GET /events/{id}/report | reports.view + managed domain | counts grouped by registration/allocation/task status |
| POST /tasks | tasks.manage + managed domain | TaskCreate ->201 Task |
| GET /tasks | tasks.view, scoped manager or own assignments | required domain_id;status,pagination ->TaskPage |
| GET /tasks/report | reports.view + managed domain | required domain_id;aware starts_at/ends_at creation-date filters ->`{counts:{status:count}}` |
| GET /tasks/{id} | tasks.view, scoped manager or own assignment | Task |
| PATCH /tasks/{id} | tasks.manage + scope | TaskFields +version ->Task |
| POST /tasks/{id}/state | same manager | `{status,version,reason?}` ->Task |
| POST /tasks/{id}/assignees | same manager | `{user_id,version:0 for new or prior version}` ->201 Assignee |
| GET /tasks/{id}/assignees | task read scope; own only for Volunteer | AssigneePage |
| PATCH /tasks/{id}/assignees/{user_id} | tasks.manage for cancellation; tasks.respond for own responses | `{status,version}` ->Assignee |
| GET /tasks/{id}/history | task read scope, own-target/global task entries only for Volunteer | TaskActivityPage |

EventFields: title(1..200 nonblank),event_type(BLOOD_CAMP/AWARENESS/TRAINING/OTHER),
description?(<=5000),venue?(<=500),aware starts_at/ends_at/registration_opens_at/
registration_closes_at,volunteer_target?/donor_target?(0..100000). End>start>=close>open.
EventCreate adds domain_id. Event adds UUID/domain,status,version,cancellation_reason,
creator/created_at/updated_at. New events begin PLANNED; legacy unknown domain rows
are preserved for explicit reconciliation and omitted from normal scoped APIs.

Lifecycle: PLANNED->REGISTRATION_OPEN->REGISTRATION_CLOSED->ONGOING->COMPLETED;
any nonterminal state may cancel with reason. Edits stop at ONGOING; allocated event
intervals cannot change. Registration requires both open state and current window.
Full capacity returns explicit WAITLISTED, never hidden over-allocation. REGISTERED,
SELECTED and ATTENDED reserve places; WAITLISTED does not. Registration transitions:
REGISTERED->SELECTED/WAITLISTED/REJECTED/CANCELLED; WAITLISTED->SELECTED/REJECTED/
CANCELLED; SELECTED->ATTENDED/CANCELLED. ATTENDED requires a started event and manager.
A Volunteer cannot choose another user's identity; managers can select active Volunteer
targets. Donor registration additionally requires donor.manage and donor-domain scope.
Registration responses expose IDs/type/status/version/timestamps/actor, no donor contacts.

Allocation: UUID,event/registration/user IDs,responsibility,shift,assigned actor,version,
status,created_at. Requires selected active Volunteer registration and active membership;
shift must fit event and not overlap another active shift for that Volunteer. ASSIGNED
->ACCEPTED/DECLINED by owner; ACCEPTED->COMPLETED by owner/manager; active->CANCELLED
by manager. Reassignment cancels the old allocation and creates a new one, preserving
history. Event/registration cancellation cancels active allocations in the same transaction.

TaskFields:title(nonblank<=200),description?(<=5000),priority LOW/NORMAL/HIGH/URGENT,
aware due_at?. TaskCreate adds domain_id,event_id? (same domain, open event). Task includes
UUID,scope,creator,timestamps,status/version/reason. OPEN->IN_PROGRESS/CANCELLED;
IN_PROGRESS->COMPLETED/CANCELLED; completion rejects unfinished active assignments.
Assignee:{task_id,user_id,assigned_by_user_id,assignment_status,version,assigned_at}.
Owner ASSIGNED->ACCEPTED/DECLINED, ACCEPTED->COMPLETED; manager may CANCEL. Declined/
cancelled assignments can be reassigned using their current version. Accepting starts
the task; finishing its last active assignment completes it. Task/assignment cancellation
and prior attribution stay recoverable in append-only activity, never deleted.

New default grants: events.view/tasks.view all roles; events.register,
events.allocations.respond/tasks.respond Volunteer only. Existing explicit management/
report grants are unchanged. Manager/domain locks, SQL guards and optimistic versions
protect capacity and state. Assignment notification/outbox/history/audit writes commit
atomically; payloads contain static generic messages, not donor/patient details.
`/me/assignments` now includes own event allocations; volunteer task counts use scoped
actual task data. Event reports aggregate counts without contact fields.

## Phase3G — meetings, audience snapshots and absence

Prefix `/api/v1`; every route requires an active session. New default grants
meetings.view,attendance.view_own,absence.request are explicit for all roles.
Existing meetings.manage/attendance.manage/reports.view still require managed owner
domain. View permission alone never exposes meeting details/URL outside its recipient
snapshot. Managers use explicit permissions; no hierarchy inheritance is introduced.
List responses `{items,limit,offset}` use limit1..100/default25,offset>=0.

| Method/path | Permission/scope | Contract |
|---|---|---|
| POST /meetings | meetings.manage + owner domain | MeetingCreate ->201 Meeting |
| GET /meetings | meetings.view, own snapshot or manager | required domain_id,status?,pagination ->MeetingPage |
| GET /meetings/{id} | same read scope | Meeting (contains private meeting_url only for authorized reader) |
| PATCH /meetings/{id} | meetings.manage + scope | MeetingFields +version,audience?,reason? ->Meeting |
| POST /meetings/{id}/state | same manager | `{status,version,reason?}` ->Meeting |
| GET /meetings/{id}/targeting | same manager | Audience configuration |
| GET /meetings/{id}/audience | same manager | RecipientPage with user_id,role_snapshot,is_mandatory_snapshot,snapshotted_at |
| GET /meetings/{id}/attendance | attendance.manage + scope | AttendancePage |
| GET /meetings/{id}/attendance/me | attendance.view_own + recipient scope | own AttendancePage |
| PUT /meetings/{id}/attendance/{user_id} | attendance.manage + scope | `{attendance_status,version:0 if absent,reason?}` ->Attendance |
| GET /meetings/{id}/attendance/{user_id}/history | own recipient or scoped attendance manager | protected AttendanceHistoryPage |
| POST /meetings/{id}/absence-requests | absence.request + own snapshot, upcoming scheduled meeting | `{reason:8..500 meaningful characters}` ->201 Absence |
| GET /meetings/{id}/absence-requests | own recipient or scoped attendance manager | AbsencePage; reasons protected to owner/manager |
| PATCH /meetings/{id}/absence-requests/{request_id} | attendance.manage for decision, absence.request for own withdrawal | `{status:APPROVED/REJECTED/WITHDRAWN,version,reason?}` ->Absence |
| GET /meetings/{id}/absence-requests/{request_id}/history | same protected owner/manager scope | AbsenceHistoryPage |
| GET /meetings/{id}/history | meetings.manage + scope | ActivityPage with status/version,changed field names,protected change reason and old/new interval |
| GET /meetings/{id}/report | reports.view + scope | `{recipients,mandatory,attendance:{status:count},absence_requests:{status:count}}` |

MeetingFields:title(nonblank<=200),description?(<=5000),meeting_mode ONLINE/OFFLINE,
meeting_url?(http/https),venue?(<=500),aware starts_at/ends_at(end>start),is_mandatory.
ONLINE requires URL; OFFLINE requires nonblank venue and clears unused URL. Create adds
domain_id and optional Audience. Meeting includes UUID/domain,fields,status/version,
cancellation reason,creator/created_at/updated_at. Legacy unknown-domain meetings remain
LEGACY and inaccessible pending explicit reconciliation; no attendance is fabricated.

Audience:{include_domain_members:true,domain_ids:[],role_ids:[],user_ids:[]}.
When include_domain_members=true, empty domain_ids defaults to owner domain. Recipient
set is selected users UNION active members in any target domain matching any supplied
role; empty role_ids means all roles in those domains. Selected-only requires false,
nonempty user_ids and no role/domain filters. Domains<=50,roles<=5,users<=500,unique IDs.
Every target/selected member must be in manager scope. Targeting may change in DRAFT;
scheduling creates a stable recipient/role/mandatory snapshot. Later memberships,
roles or new accounts never rewrite it. Config/snapshot SQL guards prevent late changes.

DRAFT->SCHEDULED->COMPLETED; nonterminal->CANCELLED with meaningful reason>=8.
Scheduled corrections require reason/version and preserve audience/mandatory obligation;
meeting intervals with recorded attendance cannot change. No clock-based attendance
inference occurs. Snapshot materialization and generic in-app/outbox fanout commit
atomically; messages never contain URLs or absence reasons. Empty eligible audience422.

Attendance:{id,meeting_id,user_id,attendance_status:PRESENT/ABSENT/EXCUSED/LATE,
marked_by_user_id,marked_at,version}. Volunteer cannot self-mark. Non-EXCUSED marking
requires meeting started. Existing marks require a correction reason>=8 and current
version; typed immutable history retains prior status/actor/reason. SQL deferred checks
require matching history for each new mark/correction. Generic audit metadata omits
reasons and private meeting content. No record means unknown, never automatic ABSENT.

Absence:{id,meeting_id,user_id,reason,status,version,created_at,decided_by_user_id,
decided_at,decision_reason}. One request per meeting/user. REQUESTED->APPROVED/REJECTED
by scoped manager with decision reason,or WITHDRAWN by owner before decision. Approval
inserts EXCUSED plus history atomically; existing attendance returns409 and requires
the separate audited correction path. No decision may silently overwrite final records.
Concurrent/stale/terminal requests409; invalid input/transition422; permission403;
inaccessible records404; expired/missing session401. No hard deletion.

`/me/assignments` includes only the authenticated recipient's upcoming SCHEDULED
meetings, without meeting URLs. Private history reads remain owner/manager scoped.


Phase3G forward0011 additionally enforces decision-reason nonnullness,scoped interval
ends,target/mandatory snapshot consistency and attendance-bearing interval immutability
at SQL level. Own attendance-history reads require attendance.view_own just like own
attendance. No permission grants or API states change in0011.

## Phase3H — targeted notice board

Prefix `/api/v1`;active session required. New notices.view/notices.acknowledge default
explicitly to all roles. Existing notices.manage defaults Coordinator/YRC Admin/Super
Admin;Domain Lead gains no implicit grant. Configured Domain Leads remain scoped to
managed domains;organization-wide notices require a permitted global manager.
List bounds:limit1..100/default25,offset>=0;typed pages contain items/limit/offset.

| Method/path | Permission/scope | Contract |
|---|---|---|
| POST /notices | notices.manage + owner-domain/global scope | NoticeCreate ->201 Notice |
| GET /notices | notices.view for active recipient board;notices.manage for manage=true | domain_id?,state?,pagination ->NoticePage |
| GET /notices/{id} | eligible active publication recipient or permitted manager | Notice |
| PATCH /notices/{id} | scoped notices.manage,draft only | NoticeFields +version,audience? ->Notice |
| POST /notices/{id}/publish | same manager | `{version}` ->Notice;atomic recipients/outbox |
| POST /notices/{id}/schedule | same manager | `{version,publish_at:aware future}` ->Notice |
| POST /notices/{id}/cancel-schedule | same manager | `{version}` ->DRAFT Notice,including blocked schedule |
| POST /notices/{id}/pin | same manager,active publication | `{version,is_pinned}` ->Notice |
| POST /notices/{id}/state | same manager | `{version,state:WITHDRAWN/ARCHIVED,reason?}` ->Notice |
| GET /notices/{id}/targeting | same manager | Audience |
| GET /notices/{id}/history | same manager | HistoryPage (safe fields/states/attachment IDs,times) |
| POST /notices/{id}/acknowledge | notices.acknowledge + notices.view + eligible snapshot | `{}` ->Acknowledgement;idempotent while active |
| GET /notices/{id}/recipients | notices.manage +reports.view + scope | RecipientPage,optional outstanding=true |
| GET /notices/{id}/acknowledgements | same report authority | same RecipientPage |
| GET /notices/{id}/acknowledgements/export | same report authority | bounded text/csv;max5000 rows;audited,formula-safe |
| POST /notices/{id}/attachment | scoped notices.manage,draft only | filename query +bounded raw PDF/JPEG/PNG ->201 Attachment |
| GET /files/notice-attachments/{asset_id}/content | notices.view + recipient/manager scope | integrity-verified private PDF/image bytes;no public URL |

NoticeFields:title(nonblank1..200),body(nonblank1..20000),expires_at?(aware),requires_ack
(defaultfalse),is_pinned(defaultfalse). Create adds domain_id?(NULL organization-wide)
and optional Audience. Notice includes UUID/scope,fields,state/version,is_legacy,
attachment_file_id,published_at?,publish_at?,creator/timestamps,scheduled_by_user_id?,
publish_attempt_count,publish_blocked,next_publish_attempt_at,last_publish_error?.
It never returns storage keys/paths or tokens. Last errors are safe codes only.

Audience:{all_active:false,include_filter_members:true,domain_ids:[],role_ids:[],user_ids:[]}.
all_active=true is organization-wide only and cannot combine filters. Otherwise recipients
are selected users UNION filter matches:active users in any configured domain AND any
supplied role. Empty role rows means all roles. Empty domains defaults to owner domain
for scoped notices;global notices with no domain filter target all active users,including
authorized accounts without a domain membership. Selected-only mode sets
include_filter_members=false and requires only nonempty user_ids. IDs unique,max50
 domains/5 roles/500 users. Every target must be inside actor's configured manager scope.

New notices:DRAFT->PUBLISHED or DRAFT->SCHEDULED->PUBLISHED;cancel schedule->DRAFT;
PUBLISHED->WITHDRAWN/EXPIRED;DRAFT/WITHDRAWN/EXPIRED/LEGACY->ARCHIVED. Published content,
audience and required-ack obligation are frozen;pin/unpin is independently versioned.
Withdrawal reason>=8 required. Expired/withdrawn notices never appear on the active board;
nonmanager detail/download/ack routes also enforce current publication/expiry.

A standalone notification worker polls SQL schedules and expiry even when FCM is
disabled. Publication creates one deterministic recipient/role/ack snapshot and generic
in-app/outbox events transactionally. SKIP LOCKED rows and versions prevent duplicates.
Scheduled actor authority is rechecked at execution;revocation parks blocked work with
AUTHORITY_REVOKED. Bounded retry/backoff records NO_RECIPIENTS/PUBLISH_FAILED and blocks
at configured maximum (YRC_NOTICE_PUBLISH_MAX_ATTEMPTS,default5). Manager may cancel,
review and reschedule;work is retained. Missed schedules that already expired become
EXPIRED with no invented publication timestamp,recipients or notifications.

Acknowledgement:{notice_id,user_id,acknowledged_at};identity comes only from Principal.
Requires snapshot requires_ack=true,active publication and explicit own permission.
Unique notice/user prevents concurrent duplicates;history and acknowledgements are SQL
immutable. RecipientPage adds recipient_count,acknowledged_count,outstanding_count;
items contain user UUID,role snapshot,ack requirement/origin/snapshot time and optional
ack timestamp. Outstanding refers to the publication snapshot,not mutable memberships.
Exports use stable UUID/role/time columns,omit contacts and return413 above5000 rows.

Attachment:{id,mime_type,size_bytes,sha256}. Upload uses existing actual signature,
PDF/image parsing,size/pixel/path checks;NOTICE_ATTACHMENT only,no OCR. Draft replacement
preserves old/new references in immutable history. Downloads authorize the current
attachment and verify SHA/size/backend. Database errors after storage retain private
objects,including uncertain commits;operator reconciliation remains required. No public
objects or unrestricted historical draft downloads. OpenAPI describes binary and CSV
content types explicitly. Standard errors401/403/404/409/422,unsupported types415,
size/export limit413,storage integrity/unavailability503.

Legacy published notices import current authorized active readers at migration0012,
marked LEGACY_CURRENT_ACCESS with actual migration timestamp. This preserves current
no-role/all-active and role-filter visibility;it is not evidence of original historical
delivery. No legacy notification replay,acknowledgement or actor is fabricated. Unknown
unpublished lifecycle remains LEGACY for manager reconciliation. Original publication
timestamps,including unknown NULL,are retained. Historical snapshots never change with
later role/domain membership updates.

## Phase3I — scoped reporting,audit,encrypted backups and staged recovery

All routes below have prefix `/api/v1`. No endpoint accepts database URLs,paths,
storage keys,shell arguments or external credentials. Unauthenticated401;permission403;
unknown/out-of-scope404;stale/state/idempotency conflict409;invalid input422;export
limit413. List limits1..100(default25),offset>=0 unless cursor pagination is stated.
No new role grants are introduced;explicit existing permissions remain authoritative.

### Reports and safe audit queries

| Method/path | Permission/scope | Query/response |
|---|---|---|
| GET /reports/overview | reports.view,managed domain or explicit global scope | Required aware starts_at/ends_at,optional domain_id;Overview |
| GET /reports/volunteer-contributions | same | Same bounds plus limit/offset;ContributionPage |
| GET /reports/export | same | Same required bounds;bounded text/csv,transactionally audited |
| GET /audit | audit.view,managed domain or explicit global scope | limit,before_id,actor_id,action,entity_type,entity_id,starts_at,ends_at;AuditPage |

Range is start-inclusive/end-exclusive,positive,maximum YRC_REPORT_MAX_RANGE_DAYS
(default366). Naive times are invalid. Domain Lead must supply managed domain_id;
Coordinator/YRC Admin/Super Admin can use their configured global scope. No hierarchy
permission inheritance. Current memberships are explicitly current counts,not historical
claims. Donation date uses organization calendar (Asia/Kolkata) before timestamp bounds.

Overview contains domain_id,starts_at,ends_at,metrics map of typed category/status counts,
donated_units and the nonmedical tracking label. Categories cover requests,donors,
completed donations,blood groups,goodies,current Volunteer memberships,coordination,
matches,events,registrations,allocations,tasks,meetings,attendance,absence requests,
notices and acknowledgements. Matches/tags are never counted as completed donations.
Contributions contain only user_id and numeric self_donations,arranged_donations,
recorded_donations,request_participations,event_allocations,task_assignments,
attendance_marks;tag alone does not establish actual participation. Response
{items,limit,offset}. No contact/patient fields or meeting URLs.
CSV columns source,id,occurred_at,state;maximum YRC_REPORT_EXPORT_LIMIT(default5000),
no silent truncation. Shared renderer protects formula cells. Export audit stores count
and scope IDs only. Patient,donor-contact and document exports are not implemented.

Audit response {items,next_before_id};each event contains id,actor_user_id,action,
entity_type,entity_id,domain_id,after_data,created_at. Projection allowlists safe IDs,
counts,states,changed-field names and configured permission keys;arbitrary free text,
contacts,raw legacy JSON and reasons are excluded. Unknown actions/entities are labelled
legacy rather than echoed. New writes capture known domain;old unknown domains remain
NULL,visible only to authorized global audit readers. Cursor is strictly descending ID.
UPDATE/DELETE/TRUNCATE are SQL-blocked;no generic audit mutation API exists.

### Backup and restore APIs

| Method/path | Permission/role | Contract |
|---|---|---|
| POST /backups | backup.manage + literal Super Admin | {idempotency_key:UUID};202 Backup(QUEUED) |
| GET /backups | backup.view | optional status,limit,offset;BackupPage |
| GET /backups/worker-health | backup.view | {state,last_seen_at,safe_error_code} |
| GET /backups/{id} | backup.view | Backup |
| GET /backups/{id}/history | backup.view | {items:BackupActivity[],limit,offset} |
| POST /restores | backup.manage + literal Super Admin | {idempotency_key,backup_run_id,reason};202 Restore(REQUESTED) |
| GET /restores | same | {items:Restore[],limit,offset} |
| GET /restores/{id} | same | Restore |
| POST /restores/{id}/decision | same,distinct from initiator | {version,decision:APPROVE/REJECT,reason};Restore |
| GET /restores/{id}/history | same | {items:RestoreActivity[],limit,offset} |

Default backup.view=YRC Admin/Super Admin;backup.manage=Super Admin. A configured
permission alone never substitutes for the literal restore-role requirement. Reasons
trim to8..500 characters;client actor IDs/commands/extra fields422. Idempotency keys
repeat the same request;different context409. Approval requires active distinct SA
and current version;repeated/stale decision409. No self-approval or implicit hierarchy.

Backup fields:id,backup_type,status,version,is_legacy,queued_at,started_at,
completed_at,triggered_by_user_id,checksum_sha256,size_bytes,storage_backend,
encryption_algorithm,encryption_key_id,verified_at,source_revision,attempt_count,
max_attempts,next_attempt_at,safe_error_code,retired_at. storage_key,namespace,URLs,
credentials,raw tool errors and lease tokens are never returned. Page={items,limit,offset}.
Activity:id,backup_run_id,actor_user_id,event_type,old_status,new_status,version,
safe_error_code,created_at. Old legacy rows retain unknown/unverified metadata.

Restore fields:id,backup_run_id,initiated_by_user_id,approved_by_user_id,status,reason,
approval_reason,approved_at,pre_backup_run_id,started_at,completed_at,created_at,version,
is_legacy,source_revision,validated_revision,staging_verified_at,staging_checks,
safe_error_code. Detailed reasons are exposed only through SA-scoped recovery APIs,
never generic audit/inbox. RestoreActivity substitutes restore_id for backup_run_id.

Backup QUEUED->RUNNING->SUCCEEDED or bounded retry QUEUED/terminal FAILED;expired leases
recover with new fencing token. Verified SUCCEEDED->RETIRING->RETIRED only under
configured retention and no active restore reference. Retiring commits before deletion.
A success means actual encrypted upload/download/hash/decrypt verification,not queueing.

Restore REQUESTED->APPROVED/REJECTED;APPROVED->PRE_BACKUP->RUNNING->STAGED. Failed
pre-backup may become FAILED;revoked authority or ambiguous execution becomes BLOCKED.
A verified encrypted pre-backup is mandatory. STAGED includes actual source/revision and
{live:200,ready:200,unauthenticated:401} after isolated pg_restore/Alembic/Uvicorn checks.
It never means production cutover. Expired RUNNING is blocked rather than destructively
retried. There is no source-overwrite or arbitrary target endpoint. Historical legacy
SUCCEEDED records are preserved but not manufactured by the new workflow.

Workers execute independently of Uvicorn. Backup disabled keeps jobs queued and reports
DISABLED,not success. Push/OCR/live S3 acceptance is separate. Native privilege separation,
key custody,offsite storage,retention,staging isolation and manual production cutover are
documented in [operator runbook](backup-recovery-runbook.md). Private file reconciliation
is dry-run/operator-assisted only;negative references never authorize automatic deletion.

## Public Cloudinary requisition pages and donor images (migrations0014/0015)

This section supersedes private-only delivery for NEW Cloudinary-mode requisitions.
Anyone with a returned public image URL can view it without authentication. Uploads,
metadata enumeration,patient/contact fields and OCR remain authenticated/scoped. Existing
private requisitions and donation evidence remain on their original private adapters.
Configuration,limits and legacy migration are in cloudinary-operations.md.

All paths use /api/v1. No credential/public ID/SDK response is returned. Public image
URLs are versioned HTTPS Cloudinary URLs;no signed download or public upload credential.

| Method/path | Authorization | Request/response |
|---|---|---|
| POST /files/requisition-documents | authenticated active member | Binary PDF/PNG/JPEG,filename query;201 DocumentUpload |
| GET /files/requisition-documents/{document_id} | uploader or existing request-sensitive access | Document metadata/ordered pages |
| POST /files/requisitions | authenticated active member | Existing route;DocumentUpload when public provider enabled,typed LegacyUpload for images when disabled;valid PDFs503 without provider |
| POST /donors/{donor_id}/image | donor.manage + managed domain,active donor | Binary PNG/JPEG,filename and current version query;201 DonorImage |
| GET /files/{asset_id}/content | existing uploader/request-specific access | Compatibility verified PNG/JPEG stream;legacy PDF409 until conversion |

Document contains document_id,original_filename,original_mime_type,original_size,
source_sha256,page_count,storage_mode,pages[{page_number,asset_id,url}]. DocumentUpload
also includes id(first-page compatibility anchor),ocr_extraction_id,ocr_status=QUEUED.
No source PDF asset is created in Cloudinary mode. All PDF pages become separate PNG
assets;source SHA256/size describe original upload,asset SHA256/size describe delivered
verified image bytes. Direct JPEG/PNG images are uploaded unchanged with original MIME,
size,SHA256 and embedded metadata;only PDFs are rasterized. Page numbers are contiguous from1. Upload is not request creation.

Example response(shape only;URLs depend on configured cloud/random ID):

```json
{
  "document_id":"d2ef102a-f947-4d5e-a9e3-08bd5c1add2e",
  "original_filename":"requisition.pdf",
  "original_mime_type":"application/pdf",
  "original_size":12000,
  "source_sha256":"<64 hex characters>",
  "page_count":2,
  "storage_mode":"PUBLIC_IMAGES",
  "pages":[
    {"page_number":1,"asset_id":"cd0f95e4-e1cf-4166-a26e-de039fb95e66","url":"https://res.cloudinary.com/<cloud>/image/upload/v1/yrc/requisition-pages/<random-id>.png"},
    {"page_number":2,"asset_id":"6b9aef2e-d95c-4a2d-a69d-6dba21ee58ca","url":"https://res.cloudinary.com/<cloud>/image/upload/v1/yrc/requisition-pages/<random-id>.png"}
  ],
  "id":"cd0f95e4-e1cf-4166-a26e-de039fb95e66",
  "ocr_extraction_id":"7509a1b8-fcb4-4923-9d0f-5a7551b989a2",
  "ocr_status":"QUEUED"
}
```

POST /requests accepts requisition_document_id instead of requisition_file_id,plus
existing ocr_extraction_id/domain/reviewed fields. At least one file/document reference
is mandatory;if both are supplied they must identify that document's first page.
The server verifies every owned page,matching OCR and one-time request binding. Existing
file-ID clients work because the server resolves their document from the anchor. Every
explicit request.create holder may submit;there is no administrative approval state.
Authorized request detail/create responses include requisition_document_id and nested
requisition_document with all page URLs;restricted summaries/details do not expose them.
Legacy PDF documents have LEGACY_PRIVATE mode,unknown page_count and empty pages;their
original private asset reference remains preserved for operator conversion.

GET /ocr/{id} preserves existing owner scope/fields and adds requisition_document_id,
page_results[{page_number,status,field_confidence,fields_found,error_code?}]. Every public
page is processed in order,with shared field validation/confidence rules. Conflicting
fields require manual input;partial page failure remains recoverable. Raw OCR text/page
boundaries are never returned by this endpoint.

DonorImage contains donor_id,asset_id,image_url,version,verified_at. Donor directory/detail
responses add nullable image_asset_id/image_url for the current profile image without
exposing any additional contact information. Replacement requires the latest donor
version;two concurrent writes cannot both succeed. Previous image deletion is queued
transactionally and only attempted after acknowledged commit. A failed/uncertain commit
retains both images;failed deletion remains retryable. Attributed image history is
append-only and SQL prevents retired images from being reattached.

Status codes:401 unauthenticated;403 missing donor.manage/request.create;404 missing or
out-of-scope document/donor;409 duplicate source/reuse/stale version;413 body/render byte
limit;415 unsupported/mismatched type;422 unsafe/malformed/encrypted/active PDF,image
pixel/dimension/frame limits or invalid request;503 disabled/unavailable public provider
or integrity failure. Provider errors/credentials/storage IDs are not included.

Rendering limits are configurable:YRC_REQUISITION_PDF_MAX_PAGES(1..10,default10),
YRC_REQUISITION_RENDER_DPI(72..300,default200),YRC_PUBLIC_IMAGE_MAX_PIXELS(up to16million)
and YRC_PUBLIC_IMAGE_MAX_DIMENSION(up to10000 per axis). These bounded settings preserve
SQL/parser ceilings;body/page/total-byte limits remain configurable as documented.
