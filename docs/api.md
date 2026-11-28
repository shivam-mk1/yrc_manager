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
