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
contains exactly the API-supported revision (`0002`). It returns 200 with
`{"status":"ready"}` only after both checks succeed. Connection errors, missing
migration tables and an unsupported revision return 503 with a generic status;
credentials, database errors and revision details are not exposed. Probe behavior
has integration tests written, but has not been exercised against PostgreSQL yet.

There are no operational endpoints yet for requests, donors, donations, goodies,
files, OCR, events, meetings, notices or backups. Their reference tables do not
constitute an implemented API. OpenAPI is generated from the implemented routes
when local API documentation is enabled.
