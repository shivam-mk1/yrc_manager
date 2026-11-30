# Phase 3D — durable notification delivery design

Baseline: clean main at 97437f641529cb8e2d361aaadc57674c086823ea,
matching origin/main. User-verified CI run 46365600188 passed 359 tests with zero
skips through 0006. GitHub run API metadata was unavailable during inspection;
this does not replace or alter that supplied evidence. Migrations 0001–0006 remain
immutable. Original schema/product document/mockup and current modules reviewed.

## Transaction and state model (migration 0007)

Every new notifications INSERT atomically creates one notification_outbox row via
an AFTER INSERT trigger. This covers existing request-tag operations without changing
their service transaction. No pre-commit worker can observe that row. Legacy inbox
rows are not silently replayed or backfilled. Notification content/recipient/reference
and event dedupe keys become immutable; read/push status may change. The existing
0004 tag trigger keeps recipient/event/static-content checks, but its NOT_REQUIRED-only
restriction must be extended to permit real delivery status changes.

Outbox: notification/recipient/event, unique dedupe key, PENDING/LEASED/RETRY/DISABLED/
DELIVERED/DEAD, attempts/max attempts, due time, owner UUID/token UUID, expiry, safe
error code, delivered time. SQL enforces consistent leases/states and immutable
identity; no hard deletion. A unique notification reference prevents duplicate work.
A per-device delivery table preserves acknowledged sends across retries. Provider
acknowledgement loss can duplicate external delivery: semantics are at least once,
not exactly once. Static payload contains only the notification UUID and a generic
YRC update message, never patient/donor content or arbitrary inbox text.

Workers claim bounded rows using FOR UPDATE SKIP LOCKED and commit leases before
provider calls. Completion and per-device acknowledgement require the current token
and unexpired lease. Expired final-attempt work becomes DEAD; other abandoned leases
are reclaimable. Exponential retry is bounded. Disabled provider parks durable work
as DISABLED without incrementing attempts, with NOT_REQUIRED inbox push status;
enabling delivery later makes parked rows claimable. No tokens/inactive recipient
parks work as DISABLED with a safe reason, never falsely SENT or permanently discarded.
Provider errors use allowlisted codes; exception text is never persisted/logged.
Invalid tokens deactivate only the exact registered device/version. Successful
sends set SENT only after provider acknowledgement. Partial per-device success is
retained; all-invalid/no-device cases remain available for future valid registration.

## Provider and device boundaries

Provider protocol supports disabled and configurable optional FCM adapters. Firebase
Admin SDK is an optional extra and imported only when configured. Credentials come
from a server-configured path/application credentials; no API selects credentials.
Initialization failure reports NOT_CONFIGURED and retains work. Deterministic providers
exist only in tests; no production fake endpoints or fake SENT state.
Official references: https://firebase.google.com/docs/admin/setup and
https://firebase.google.com/docs/cloud-messaging/send/admin-sdk .

Authenticated users register/list/remove their own devices through /api/v1/devices.
Responses contain UUID/platform/active/last_seen only, never raw token/hash. Token
ownership is immutable; another member cannot take over a known token. Token hash
supports bounded lookup, raw token remains sensitive database data. Registrations
are serialized per user, capped for active devices, and durably rate limited including
failed attempts. Removal is deactivation, not deletion. Existing explicit session
checks suffice for own-device operations; no new hierarchy grants are introduced.
New notifications.ops permission grants operational aggregate health only to Super
Admin explicitly. It exposes state counts/oldest due time, never token/recipient text.

## API and worker

POST /devices, GET /devices (pagination), DELETE /devices/{id}; own identity derived
from Principal. GET /notifications/delivery-health: notifications.ops only.
Existing inbox/unread/read contracts remain unchanged. Internal emit helper accepts
only allowlisted event types and static templates, safe UUID references and dedupe
keys; notification and outbox share caller's transaction.

Standalone: python -m yrc.modules.notifications.worker --once / continuous polling,
bounded batch, signal-aware graceful shutdown, lease expiry recovery, safe health
counts. No network calls in SQL transactions or FastAPI background tasks. Deploy as
a separate unprivileged service using existing API database; optional outbound FCM
access only. Disabled is the default. Live FCM acceptance remains deployment-dependent.

## Acceptance

Real PostgreSQL tests: tag/outbox commit/rollback, dedupe, concurrent SKIP LOCKED
claims, fenced stale/expired completion, crash recovery, max attempts/dead letter,
provider failure/disabled/no-device states, invalid-token version protection, partial
success, device ownership/rate limits/privacy, immutable history/identity, upgrade
0006 preservation and fresh migration. Unit tests: retry bounds, provider contract,
SecretStr/validation. OpenAPI route/response contracts verified. Preserve all 359
baseline tests unchanged; full --require-integration gate, fresh/upgrade, real HTTP,
Ruff, compilation, whitespace checks and actual counts before Phase 3E.
