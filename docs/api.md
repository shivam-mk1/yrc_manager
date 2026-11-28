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
contains exactly the API-supported revision (now `0003`). It returns 200 with
`{"status":"ready"}` only after both checks succeed. Connection errors, missing
migration tables and an unsupported revision return 503 with a generic status;
credentials, database errors and revision details are not exposed. Probe behavior
was verified for foundation revision 0002 in the supplied successful CI run;
the Phase 3A revision requires a new passing run.

Donor, donation, goodies, event, meeting, notice and backup execution APIs remain
unimplemented. Phase 3A routes are documented below. OpenAPI is generated from
implemented routes when local API documentation is enabled.

# Phase 3A — private requisitions, OCR and blood requests

These routes are implemented; Phase 3A PostgreSQL/CI validation is pending.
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
3A does not add a join/tag endpoint. Original uploaders can access their own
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
