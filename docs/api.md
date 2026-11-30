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
contains exactly the API-supported revision (now `0004`). It returns 200 with
`{"status":"ready"}` only after both checks succeed. Connection errors, missing
migration tables and an unsupported revision return 503 with a generic status;
credentials, database errors and revision details are not exposed. Probe behavior
was verified for foundation revision 0002 in the supplied successful CI run;
Phase 3A revision 0003 also passed its CI run; Phase 3B requires its own run.

Donor, donation, goodies, event, meeting, notice and backup execution APIs remain
unimplemented. Phase 3A routes are documented below. OpenAPI is generated from
implemented routes when local API documentation is enabled.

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
is pending. All routes require an active authenticated account. No external push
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
and actual HTTP checks. See `phase3c-validation.md` for evidence and the pending CI delivery. Prefix every path below with `/api/v1`. All require an active,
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
