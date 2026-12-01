# Backend inventory at migration0015

Inventory generated from the migrated dedicated validation database and current FastAPI OpenAPI.
No runtime account data,credentials or private content are included. Grants are migration defaults;
actual configured grants remain database-driven with no hierarchy inheritance. Domain scope and
additional literal-role/ownership checks still apply even when a permission is granted.

## Explicit default permission matrix

| Permission | Volunteer | Domain Lead | Coordinator | YRC Admin | Super Admin |
|---|---|---|---|---|---|
| absence.request | Yes | Yes | Yes | Yes | Yes |
| assignments.own | Yes | Yes | Yes | Yes | Yes |
| attendance.manage | — | Yes | Yes | Yes | Yes |
| attendance.view_own | Yes | Yes | Yes | Yes | Yes |
| audit.view | — | — | — | Yes | Yes |
| backup.manage | — | — | — | — | Yes |
| backup.view | — | — | — | Yes | Yes |
| donation.record | Yes | Yes | Yes | Yes | Yes |
| donor.manage | — | Yes | Yes | Yes | Yes |
| donor.view | Yes | Yes | Yes | Yes | Yes |
| events.allocations.respond | Yes | — | — | — | — |
| events.manage | — | Yes | Yes | Yes | Yes |
| events.register | Yes | — | — | — | — |
| events.view | Yes | Yes | Yes | Yes | Yes |
| goodies.mark_provided | — | Yes | — | — | — |
| goodies.override | — | — | — | Yes | Yes |
| goodies.view | — | Yes | Yes | Yes | Yes |
| meetings.manage | — | Yes | Yes | Yes | Yes |
| meetings.view | Yes | Yes | Yes | Yes | Yes |
| notices.acknowledge | Yes | Yes | Yes | Yes | Yes |
| notices.manage | — | — | Yes | Yes | Yes |
| notices.view | Yes | Yes | Yes | Yes | Yes |
| notifications.ops | — | — | — | — | Yes |
| permissions.manage | — | — | — | — | Yes |
| reports.view | — | Yes | Yes | Yes | Yes |
| request.create | Yes | Yes | Yes | Yes | Yes |
| request.fulfillment.manage | — | Yes | Yes | Yes | Yes |
| request.manage | — | Yes | Yes | Yes | Yes |
| request.matches.manage | — | Yes | Yes | Yes | Yes |
| request.participate | Yes | — | — | — | — |
| request.tag_volunteers | — | Yes | Yes | Yes | Yes |
| request.view | Yes | Yes | Yes | Yes | Yes |
| roles.manage | — | — | — | Yes | Yes |
| tasks.manage | — | Yes | Yes | Yes | Yes |
| tasks.respond | Yes | — | — | — | — |
| tasks.view | Yes | Yes | Yes | Yes | Yes |
| users.manage | — | — | — | Yes | Yes |
| volunteers.availability.own | Yes | — | — | — | — |
| volunteers.availability.view | — | Yes | Yes | Yes | Yes |
| volunteers.membership.manage | — | — | — | Yes | Yes |
| volunteers.view | — | Yes | Yes | Yes | Yes |

Routine goodies provision is Domain Lead-only;oversight/override are separate.
backup.manage plus literal Super Admin is required for recovery mutations;distinct approval is mandatory.
Volunteer self-service endpoints enforce authenticated ownership and active membership where required.

## API inventory

Each route has typed OpenAPI request/response contracts. See api.md for permissions,privacy,
pagination,versions,idempotency and errors. Uploads are authenticated binary streams;only requisition page/donor-image delivery URLs are public. Other assets remain private.

| Method | Path | Module/tag |
|---|---|---|
| GET | /api/v1/audit | Audit |
| POST | /api/v1/auth/invitations | Authentication |
| POST | /api/v1/auth/invitations/accept | Authentication |
| POST | /api/v1/auth/login | Authentication |
| POST | /api/v1/auth/logout | Authentication |
| GET | /api/v1/auth/me | Authentication |
| GET | /api/v1/backups | Backup and approved staging recovery |
| POST | /api/v1/backups | Backup and approved staging recovery |
| GET | /api/v1/backups/worker-health | Backup and approved staging recovery |
| GET | /api/v1/backups/{backup_id} | Backup and approved staging recovery |
| GET | /api/v1/backups/{backup_id}/history | Backup and approved staging recovery |
| GET | /api/v1/devices | Own push devices |
| POST | /api/v1/devices | Own push devices |
| DELETE | /api/v1/devices/{device_id} | Own push devices |
| GET | /api/v1/domains | Administration |
| GET | /api/v1/donations | Donations, matching and goodies |
| POST | /api/v1/donations | Donations, matching and goodies |
| GET | /api/v1/donations/{donation_id} | Donations, matching and goodies |
| POST | /api/v1/donations/{donation_id}/goodies/override | Donations, matching and goodies |
| POST | /api/v1/donations/{donation_id}/goodies/provided | Donations, matching and goodies |
| GET | /api/v1/donations/{donation_id}/history | Donations, matching and goodies |
| POST | /api/v1/donations/{donation_id}/photo | Donations, matching and goodies |
| GET | /api/v1/donors | Donors |
| POST | /api/v1/donors | Donors |
| GET | /api/v1/donors/{donor_id} | Donors |
| PATCH | /api/v1/donors/{donor_id} | Donors |
| GET | /api/v1/donors/{donor_id}/donations | Donors |
| POST | /api/v1/donors/{donor_id}/image | Public requisition and donor images |
| GET | /api/v1/events | Events and camps |
| POST | /api/v1/events | Events and camps |
| GET | /api/v1/events/{event_id} | Events and camps |
| PATCH | /api/v1/events/{event_id} | Events and camps |
| GET | /api/v1/events/{event_id}/allocations | Events and camps |
| POST | /api/v1/events/{event_id}/allocations | Events and camps |
| PATCH | /api/v1/events/{event_id}/allocations/{allocation_id} | Events and camps |
| GET | /api/v1/events/{event_id}/history | Events and camps |
| GET | /api/v1/events/{event_id}/registrations | Events and camps |
| POST | /api/v1/events/{event_id}/registrations | Events and camps |
| PATCH | /api/v1/events/{event_id}/registrations/{registration_id} | Events and camps |
| GET | /api/v1/events/{event_id}/report | Events and camps |
| POST | /api/v1/events/{event_id}/state | Events and camps |
| GET | /api/v1/files/donation-photos/{asset_id}/content | Donations, matching and goodies |
| GET | /api/v1/files/notice-attachments/{asset_id}/content | Private notice attachments |
| POST | /api/v1/files/requisition-documents | Public requisition and donor images |
| GET | /api/v1/files/requisition-documents/{document_id} | Public requisition and donor images |
| POST | /api/v1/files/requisitions | Private requisitions |
| GET | /api/v1/files/{asset_id}/content | Private requisitions |
| GET | /api/v1/goodies | Donations, matching and goodies |
| GET | /api/v1/me/assignments | Volunteers |
| GET | /api/v1/me/availability | Volunteers |
| POST | /api/v1/me/availability | Volunteers |
| PATCH | /api/v1/me/availability/{window_id} | Volunteers |
| GET | /api/v1/meetings | Meetings and attendance |
| POST | /api/v1/meetings | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id} | Meetings and attendance |
| PATCH | /api/v1/meetings/{meeting_id} | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/absence-requests | Meetings and attendance |
| POST | /api/v1/meetings/{meeting_id}/absence-requests | Meetings and attendance |
| PATCH | /api/v1/meetings/{meeting_id}/absence-requests/{request_id} | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/absence-requests/{request_id}/history | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/attendance | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/attendance/me | Meetings and attendance |
| PUT | /api/v1/meetings/{meeting_id}/attendance/{user_id} | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/attendance/{user_id}/history | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/audience | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/history | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/report | Meetings and attendance |
| POST | /api/v1/meetings/{meeting_id}/state | Meetings and attendance |
| GET | /api/v1/meetings/{meeting_id}/targeting | Meetings and attendance |
| GET | /api/v1/notices | Notice board |
| POST | /api/v1/notices | Notice board |
| GET | /api/v1/notices/{notice_id} | Notice board |
| PATCH | /api/v1/notices/{notice_id} | Notice board |
| POST | /api/v1/notices/{notice_id}/acknowledge | Notice board |
| GET | /api/v1/notices/{notice_id}/acknowledgements | Notice board |
| GET | /api/v1/notices/{notice_id}/acknowledgements/export | Notice board |
| POST | /api/v1/notices/{notice_id}/attachment | Notice board |
| POST | /api/v1/notices/{notice_id}/cancel-schedule | Notice board |
| GET | /api/v1/notices/{notice_id}/history | Notice board |
| POST | /api/v1/notices/{notice_id}/pin | Notice board |
| POST | /api/v1/notices/{notice_id}/publish | Notice board |
| GET | /api/v1/notices/{notice_id}/recipients | Notice board |
| POST | /api/v1/notices/{notice_id}/schedule | Notice board |
| POST | /api/v1/notices/{notice_id}/state | Notice board |
| GET | /api/v1/notices/{notice_id}/targeting | Notice board |
| GET | /api/v1/notifications | In-app notifications |
| GET | /api/v1/notifications/delivery-health | In-app notifications |
| GET | /api/v1/notifications/unread-count | In-app notifications |
| GET | /api/v1/notifications/{notification_id} | In-app notifications |
| PATCH | /api/v1/notifications/{notification_id}/read | In-app notifications |
| GET | /api/v1/ocr/{extraction_id} | Requisition OCR |
| GET | /api/v1/reports/export | Scoped operational reports |
| GET | /api/v1/reports/overview | Scoped operational reports |
| GET | /api/v1/reports/volunteer-contributions | Scoped operational reports |
| GET | /api/v1/requests | Blood requests |
| POST | /api/v1/requests | Blood requests |
| GET | /api/v1/requests/{request_id} | Blood requests |
| GET | /api/v1/requests/{request_id}/activity | Request volunteer coordination |
| GET | /api/v1/requests/{request_id}/history | Blood requests |
| GET | /api/v1/requests/{request_id}/matches | Donations, matching and goodies |
| POST | /api/v1/requests/{request_id}/matches | Donations, matching and goodies |
| PATCH | /api/v1/requests/{request_id}/matches/{match_id} | Donations, matching and goodies |
| GET | /api/v1/requests/{request_id}/matches/{match_id}/history | Donations, matching and goodies |
| GET | /api/v1/requests/{request_id}/participants | Request volunteer coordination |
| GET | /api/v1/requests/{request_id}/participation | Request volunteer coordination |
| PATCH | /api/v1/requests/{request_id}/participation | Request volunteer coordination |
| POST | /api/v1/requests/{request_id}/participation | Request volunteer coordination |
| POST | /api/v1/requests/{request_id}/tags | Request volunteer coordination |
| DELETE | /api/v1/requests/{request_id}/tags/{volunteer_user_id} | Request volunteer coordination |
| GET | /api/v1/restores | Backup and approved staging recovery |
| POST | /api/v1/restores | Backup and approved staging recovery |
| GET | /api/v1/restores/{restore_id} | Backup and approved staging recovery |
| POST | /api/v1/restores/{restore_id}/decision | Backup and approved staging recovery |
| GET | /api/v1/restores/{restore_id}/history | Backup and approved staging recovery |
| GET | /api/v1/roles | Administration |
| PUT | /api/v1/roles/{role_id}/permissions | Administration |
| GET | /api/v1/tasks | Operational tasks |
| POST | /api/v1/tasks | Operational tasks |
| GET | /api/v1/tasks/report | Operational tasks |
| GET | /api/v1/tasks/{task_id} | Operational tasks |
| PATCH | /api/v1/tasks/{task_id} | Operational tasks |
| GET | /api/v1/tasks/{task_id}/assignees | Operational tasks |
| POST | /api/v1/tasks/{task_id}/assignees | Operational tasks |
| PATCH | /api/v1/tasks/{task_id}/assignees/{user_id} | Operational tasks |
| GET | /api/v1/tasks/{task_id}/history | Operational tasks |
| POST | /api/v1/tasks/{task_id}/state | Operational tasks |
| GET | /api/v1/users | Administration |
| PATCH | /api/v1/users/{user_id} | Administration |
| GET | /api/v1/volunteers | Volunteers |
| GET | /api/v1/volunteers/{user_id} | Volunteers |
| GET | /api/v1/volunteers/{user_id}/availability | Volunteers |
| PUT | /api/v1/volunteers/{user_id}/memberships/{domain_id} | Volunteers |

## Standalone services

| Component | Entry point | Deployment status |
|---|---|---|
| API | uvicorn yrc.main:create_app --factory | Real local/CI health tests |
| OCR | python -m yrc.modules.ocr.worker | Durable queue;live Tesseract unverified |
| Notification/notice scheduler | python -m yrc.modules.notifications.worker | PostgreSQL-tested;live FCM unverified |
| Encrypted backup/staging worker | python -m yrc.modules.backups.worker | Real synthetic pg_dump/restore/HTTP tests;production ACL/offsite/cutover unverified |
| Public committed-retirement retry | python -m yrc.modules.public_media.cleanup | Dry-run default;explicit bounded --apply,never unknown-orphan deletion |
| Private inventory | python -m yrc.modules.files.reconcile | Bounded dry-run,RETAIN only;operator fence required for manual deletion |

No email/SMS worker,Flutter,public registration,medical/compatibility decisions or production cutover API.
Optional external provider adapters never imply configured/live acceptance. See backup-recovery-runbook.md.
