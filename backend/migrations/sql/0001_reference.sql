-- YRC KIIT Blood Donation Management Application
-- Draft relational schema for PostgreSQL 15+
-- Review business rules and permissions before production migration.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- -----------------------------------------------------------------------------
-- 1. Roles and permissions
-- -----------------------------------------------------------------------------
CREATE TABLE roles (
    id              SMALLSERIAL PRIMARY KEY,
    name            VARCHAR(40) NOT NULL UNIQUE,
    hierarchy_level SMALLINT NOT NULL UNIQUE CHECK (hierarchy_level BETWEEN 1 AND 5)
);

INSERT INTO roles (name, hierarchy_level) VALUES
    ('Volunteer', 1),
    ('Domain Lead', 2),
    ('Coordinator', 3),
    ('YRC Admin', 4),
    ('Super Admin', 5)
ON CONFLICT (name) DO NOTHING;

CREATE TABLE permissions (
    permission_key VARCHAR(80) PRIMARY KEY,
    description    TEXT NOT NULL
);

INSERT INTO permissions (permission_key, description) VALUES
    ('request.create', 'Create a blood requirement request'),
    ('request.view', 'View blood requirement requests'),
    ('request.manage', 'Edit request details and update request status'),
    ('request.tag_volunteers', 'Tag volunteers on a request'),
    ('request.matches.manage', 'Create and update donor matches for a blood request'),
    ('request.fulfillment.manage', 'Monitor and update blood-request fulfillment progress'),
    ('donor.view', 'View the donor directory and donation history'),
    ('donor.manage', 'Create and update donor profiles'),
    ('donation.record', 'Record a completed donation'),
    ('goodies.mark_provided', 'Mark donor goodies as provided'),
    ('events.manage', 'Manage camps and events'),
    ('meetings.manage', 'Create and manage meetings'),
    ('attendance.manage', 'Mark and correct meeting attendance'),
    ('tasks.manage', 'Create and assign operational tasks'),
    ('notices.manage', 'Publish and manage notice-board posts'),
    ('users.manage', 'Manage YRC application users'),
    ('roles.manage', 'Assign application roles'),
    ('reports.view', 'View and export operational reports'),
    ('audit.view', 'View administrative audit history'),
    ('backup.view', 'View backup and recovery status'),
    ('backup.manage', 'Initiate approved backup and recovery operations')
ON CONFLICT (permission_key) DO NOTHING;

CREATE TABLE role_permissions (
    role_id        SMALLINT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_key VARCHAR(80) NOT NULL REFERENCES permissions(permission_key) ON DELETE CASCADE,
    PRIMARY KEY (role_id, permission_key)
);

-- Explicit grants. The API must enforce these grants server-side; hiding a button
-- in Flutter is not an authorization boundary. Higher roles may be configured to
-- inherit lower-level permissions in the authorization service.
INSERT INTO role_permissions (role_id, permission_key)
SELECT r.id, p.permission_key
FROM roles r
CROSS JOIN permissions p
WHERE r.name = 'Super Admin'
ON CONFLICT DO NOTHING;

INSERT INTO role_permissions (role_id, permission_key)
SELECT r.id, p.permission_key
FROM roles r
JOIN permissions p ON p.permission_key IN (
    'request.create','request.view','request.manage','request.tag_volunteers',
    'request.matches.manage','request.fulfillment.manage',
    'donor.view','donor.manage','donation.record','goodies.mark_provided',
    'events.manage','meetings.manage','attendance.manage','tasks.manage',
    'notices.manage','users.manage','roles.manage','reports.view','audit.view','backup.view'
)
WHERE r.name = 'YRC Admin'
ON CONFLICT DO NOTHING;

INSERT INTO role_permissions (role_id, permission_key)
SELECT r.id, p.permission_key
FROM roles r
JOIN permissions p ON p.permission_key IN (
    'request.create','request.view','request.manage','request.tag_volunteers',
    'request.matches.manage','request.fulfillment.manage',
    'donor.view','donor.manage','donation.record','goodies.mark_provided',
    'events.manage','meetings.manage','attendance.manage','tasks.manage',
    'notices.manage','reports.view'
)
WHERE r.name = 'Coordinator'
ON CONFLICT DO NOTHING;

INSERT INTO role_permissions (role_id, permission_key)
SELECT r.id, p.permission_key
FROM roles r
JOIN permissions p ON p.permission_key IN (
    'request.create','request.view','request.manage','request.tag_volunteers',
    'request.matches.manage','request.fulfillment.manage',
    'donor.view','donor.manage','donation.record','goodies.mark_provided',
    'events.manage','meetings.manage','attendance.manage','tasks.manage','reports.view'
)
WHERE r.name = 'Domain Lead'
ON CONFLICT DO NOTHING;

INSERT INTO role_permissions (role_id, permission_key)
SELECT r.id, p.permission_key
FROM roles r
JOIN permissions p ON p.permission_key IN (
    'request.create','request.view','donor.view','donation.record'
)
WHERE r.name = 'Volunteer'
ON CONFLICT DO NOTHING;

-- -----------------------------------------------------------------------------
-- 2. YRC members / application accounts / donor profiles
-- -----------------------------------------------------------------------------
CREATE TABLE people (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name   VARCHAR(160) NOT NULL,
    email       VARCHAR(254) NOT NULL,
    phone       VARCHAR(25) NOT NULL,
    is_student  BOOLEAN NOT NULL DEFAULT FALSE,
    roll_number VARCHAR(40),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (NOT is_student OR NULLIF(BTRIM(roll_number), '') IS NOT NULL)
);

CREATE INDEX idx_people_name ON people (LOWER(full_name));
CREATE INDEX idx_people_phone ON people (phone);
CREATE INDEX idx_people_email ON people (LOWER(email));

CREATE TABLE users (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id    UUID NOT NULL UNIQUE REFERENCES people(id) ON DELETE RESTRICT,
    role_id      SMALLINT NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
    login_email  VARCHAR(254) NOT NULL UNIQUE,
    password_hash TEXT,
    is_active    BOOLEAN NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at TIMESTAMPTZ
);

CREATE INDEX idx_users_role_active ON users (role_id, is_active);

CREATE TABLE donor_profiles (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    person_id         UUID NOT NULL UNIQUE REFERENCES people(id) ON DELETE RESTRICT,
    blood_group       VARCHAR(3) NOT NULL CHECK (blood_group IN
                         ('A+','A-','B+','B-','AB+','AB-','O+','O-')),
    interval_category VARCHAR(20) NOT NULL DEFAULT 'UNSPECIFIED'
                         CHECK (interval_category IN ('MALE','FEMALE','UNSPECIFIED')),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_donor_profiles_blood_group ON donor_profiles (blood_group);

-- The intervals below are the YRC-configured tracking rules supplied for this
-- draft. They are not a medical clearance decision. Blood-bank/medical staff
-- determine actual eligibility for each donation.
CREATE TABLE donation_interval_rules (
    interval_category VARCHAR(20) PRIMARY KEY
                       CHECK (interval_category IN ('MALE','FEMALE','UNSPECIFIED')),
    interval_months   SMALLINT,
    is_active         BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (interval_months IS NULL OR interval_months > 0)
);

INSERT INTO donation_interval_rules (interval_category, interval_months) VALUES
    ('MALE', 3),
    ('FEMALE', 4),
    ('UNSPECIFIED', NULL)
ON CONFLICT (interval_category) DO NOTHING;

-- -----------------------------------------------------------------------------
-- 3. Uploaded files and OCR
-- -----------------------------------------------------------------------------
CREATE TABLE file_assets (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    uploaded_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    asset_type         VARCHAR(30) NOT NULL CHECK (asset_type IN (
                           'REQUISITION_SLIP','DONATION_PHOTO','NOTICE_ATTACHMENT',
                           'EVENT_ATTACHMENT','OTHER'
                       )),
    storage_key        TEXT NOT NULL UNIQUE,
    original_filename VARCHAR(255) NOT NULL,
    mime_type          VARCHAR(120) NOT NULL,
    size_bytes         BIGINT NOT NULL CHECK (size_bytes > 0),
    sha256             CHAR(64),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE ocr_extractions (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    file_asset_id     UUID NOT NULL REFERENCES file_assets(id) ON DELETE RESTRICT,
    engine_name       VARCHAR(100),
    processing_status VARCHAR(20) NOT NULL DEFAULT 'QUEUED'
                      CHECK (processing_status IN ('QUEUED','PROCESSING','SUCCEEDED','PARTIAL','FAILED')),
    extracted_fields  JSONB NOT NULL DEFAULT '{}'::JSONB,
    field_confidence  JSONB NOT NULL DEFAULT '{}'::JSONB,
    raw_text          TEXT,
    error_message     TEXT,
    processed_at      TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_ocr_file_asset ON ocr_extractions (file_asset_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 4. Blood requirement requests and volunteer tagging
-- -----------------------------------------------------------------------------
CREATE TABLE blood_requests (
    id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_code             BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    created_by_user_id       UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    requisition_file_id      UUID NOT NULL REFERENCES file_assets(id) ON DELETE RESTRICT,
    ocr_extraction_id        UUID REFERENCES ocr_extractions(id) ON DELETE SET NULL,
    patient_name             VARCHAR(160) NOT NULL,
    required_blood_group     VARCHAR(3) NOT NULL CHECK (required_blood_group IN
                                 ('A+','A-','B+','B-','AB+','AB-','O+','O-')),
    component_type           VARCHAR(20) NOT NULL CHECK (component_type IN
                                 ('WHOLE_BLOOD','RDP','SDP','OTHER')),
    units_required           NUMERIC(5,2) NOT NULL CHECK (units_required > 0),
    hospital_name            VARCHAR(200) NOT NULL,
    hospital_address         TEXT,
    required_by              TIMESTAMPTZ,
    attendant_name           VARCHAR(160),
    attendant_phone          VARCHAR(25),
    additional_notes         TEXT,
    status                   VARCHAR(25) NOT NULL DEFAULT 'OPEN' CHECK (status IN
                                 ('OPEN','IN_PROGRESS','PARTIALLY_FULFILLED','FULFILLED','CANCELLED','EXPIRED')),
    cancellation_reason      TEXT,
    closed_at                TIMESTAMPTZ,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (status <> 'CANCELLED' OR NULLIF(BTRIM(cancellation_reason), '') IS NOT NULL)
);

CREATE INDEX idx_blood_requests_status_created ON blood_requests (status, created_at DESC);
CREATE INDEX idx_blood_requests_group_status ON blood_requests (required_blood_group, status);
CREATE INDEX idx_blood_requests_created_by ON blood_requests (created_by_user_id, created_at DESC);

CREATE TABLE request_volunteers (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id            UUID NOT NULL REFERENCES blood_requests(id) ON DELETE CASCADE,
    volunteer_user_id     UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    participation_source  VARCHAR(20) NOT NULL CHECK (participation_source IN ('TAGGED','SELF_JOINED')),
    tagged_by_user_id     UUID REFERENCES users(id) ON DELETE RESTRICT,
    participation_status  VARCHAR(20) NOT NULL DEFAULT 'NOTIFIED' CHECK (participation_status IN
                              ('NOTIFIED','ACKNOWLEDGED','WORKING','DONOR_FOUND','UNAVAILABLE','DONE','WITHDRAWN')),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (request_id, volunteer_user_id),
    CHECK ((participation_source = 'TAGGED' AND tagged_by_user_id IS NOT NULL)
        OR (participation_source = 'SELF_JOINED' AND tagged_by_user_id IS NULL))
);

CREATE INDEX idx_request_volunteers_user ON request_volunteers (volunteer_user_id, participation_status);

CREATE TABLE request_donor_matches (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id            UUID NOT NULL REFERENCES blood_requests(id) ON DELETE CASCADE,
    donor_profile_id      UUID REFERENCES donor_profiles(id) ON DELETE RESTRICT,
    arranged_by_user_id   UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    match_status          VARCHAR(20) NOT NULL DEFAULT 'IDENTIFIED' CHECK (match_status IN
                              ('IDENTIFIED','CONTACTED','CONFIRMED','DONATED','DECLINED','WITHDRAWN')),
    notes                 TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (match_status <> 'DONATED' OR donor_profile_id IS NOT NULL)
);

CREATE INDEX idx_request_donor_matches_request ON request_donor_matches (request_id, match_status);

CREATE TABLE request_status_history (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id       UUID NOT NULL REFERENCES blood_requests(id) ON DELETE CASCADE,
    old_status       VARCHAR(25),
    new_status       VARCHAR(25) NOT NULL,
    changed_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    change_note      TEXT,
    changed_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- IMPORTANT: The API must reject request creation unless a REQUISITION_SLIP
-- file_asset exists and is attached as requisition_file_id. The NOT NULL FK
-- ensures that a saved request cannot exist without its uploaded slip record.

-- -----------------------------------------------------------------------------
-- 5. Completed donation records and goodies distribution
-- -----------------------------------------------------------------------------
CREATE TABLE donations (
    id                         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    donor_profile_id           UUID NOT NULL REFERENCES donor_profiles(id) ON DELETE RESTRICT,
    request_id                 UUID REFERENCES blood_requests(id) ON DELETE SET NULL,
    request_donor_match_id     UUID REFERENCES request_donor_matches(id) ON DELETE SET NULL,
    donation_type              VARCHAR(20) NOT NULL CHECK (donation_type IN ('SELF','ARRANGED')),
    self_donor_user_id         UUID REFERENCES users(id) ON DELETE RESTRICT,
    arranged_by_user_id        UUID REFERENCES users(id) ON DELETE RESTRICT,
    recorded_by_user_id        UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    donation_date              DATE NOT NULL,
    units_donated              NUMERIC(5,2) NOT NULL DEFAULT 1 CHECK (units_donated > 0),
    donor_name_snapshot        VARCHAR(160) NOT NULL,
    blood_group_snapshot       VARCHAR(3) NOT NULL CHECK (blood_group_snapshot IN
                                   ('A+','A-','B+','B-','AB+','AB-','O+','O-')),
    is_student_snapshot        BOOLEAN NOT NULL DEFAULT FALSE,
    roll_number_snapshot       VARCHAR(40),
    email_snapshot             VARCHAR(254) NOT NULL,
    phone_snapshot             VARCHAR(25) NOT NULL,
    interval_category_snapshot VARCHAR(20) NOT NULL DEFAULT 'UNSPECIFIED'
                                   CHECK (interval_category_snapshot IN ('MALE','FEMALE','UNSPECIFIED')),
    interval_months_applied    SMALLINT CHECK (interval_months_applied IS NULL OR interval_months_applied > 0),
    photo_file_id              UUID REFERENCES file_assets(id) ON DELETE SET NULL,
    goodies_status             VARCHAR(15) NOT NULL DEFAULT 'PENDING'
                                   CHECK (goodies_status IN ('PENDING','PROVIDED')),
    goodies_provided_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    goodies_provided_at        TIMESTAMPTZ,
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (NOT is_student_snapshot OR NULLIF(BTRIM(roll_number_snapshot), '') IS NOT NULL),
    CHECK (
        (donation_type = 'SELF' AND self_donor_user_id IS NOT NULL AND arranged_by_user_id IS NULL)
        OR
        (donation_type = 'ARRANGED' AND self_donor_user_id IS NULL AND arranged_by_user_id IS NOT NULL)
    ),
    CHECK (
        (goodies_status = 'PENDING' AND goodies_provided_by_user_id IS NULL AND goodies_provided_at IS NULL)
        OR
        (goodies_status = 'PROVIDED' AND goodies_provided_by_user_id IS NOT NULL AND goodies_provided_at IS NOT NULL)
    )
);

CREATE INDEX idx_donations_donor_date ON donations (donor_profile_id, donation_date DESC);
CREATE INDEX idx_donations_goodies ON donations (goodies_status, donation_date DESC);
CREATE INDEX idx_donations_request ON donations (request_id);

-- The service must validate that SELF donations belong to the linked YRC user's
-- own person/donor profile. For ARRANGED donations, arranged_by_user_id identifies
-- the YRC member who arranged the outside donor. Photo is optional; donor details
-- are mandatory. Only Domain Leads (and audited higher-role overrides, if enabled)
-- may mark goodies as PROVIDED.

CREATE VIEW donor_donation_summary AS
WITH latest AS (
    SELECT DISTINCT ON (d.donor_profile_id)
           d.donor_profile_id,
           d.donation_date AS last_donation_date,
           d.interval_months_applied,
           d.interval_category_snapshot
    FROM donations d
    ORDER BY d.donor_profile_id, d.donation_date DESC, d.created_at DESC
)
SELECT
    dp.id AS donor_profile_id,
    dp.blood_group,
    p.full_name,
    p.email,
    p.phone,
    p.is_student,
    p.roll_number,
    dp.interval_category,
    l.last_donation_date,
    CASE WHEN l.last_donation_date IS NOT NULL
         THEN CURRENT_DATE - l.last_donation_date END AS days_since_last_donation,
    CASE WHEN l.last_donation_date IS NOT NULL
         THEN AGE(CURRENT_DATE::TIMESTAMP, l.last_donation_date::TIMESTAMP) END AS elapsed_since_last_donation,
    CASE WHEN l.last_donation_date IS NOT NULL AND l.interval_months_applied IS NOT NULL
         THEN (l.last_donation_date + (l.interval_months_applied * INTERVAL '1 month'))::DATE END
         AS configured_next_donation_date
FROM donor_profiles dp
JOIN people p ON p.id = dp.person_id
LEFT JOIN latest l ON l.donor_profile_id = dp.id;

-- Per-donation history view: allows the UI to show elapsed days/months after
-- each individual donation, not only the donor's most recent donation.
CREATE VIEW donation_history_with_interval AS
SELECT
    d.id AS donation_id,
    d.donor_profile_id,
    d.donation_date,
    d.donation_type,
    d.blood_group_snapshot,
    d.interval_category_snapshot,
    d.interval_months_applied,
    CURRENT_DATE - d.donation_date AS days_since_this_donation,
    AGE(CURRENT_DATE::TIMESTAMP, d.donation_date::TIMESTAMP) AS elapsed_since_this_donation,
    CASE WHEN d.interval_months_applied IS NOT NULL
         THEN (d.donation_date + (d.interval_months_applied * INTERVAL '1 month'))::DATE END
         AS configured_next_donation_date,
    d.goodies_status,
    d.goodies_provided_by_user_id,
    d.goodies_provided_at
FROM donations d;

-- -----------------------------------------------------------------------------
-- 6. Events, camps, meetings, attendance and operational tasks
-- -----------------------------------------------------------------------------
CREATE TABLE events (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title          VARCHAR(200) NOT NULL,
    event_type     VARCHAR(30) NOT NULL CHECK (event_type IN ('BLOOD_CAMP','AWARENESS','TRAINING','OTHER')),
    description    TEXT,
    venue          TEXT,
    starts_at      TIMESTAMPTZ NOT NULL,
    ends_at        TIMESTAMPTZ,
    volunteer_target INTEGER CHECK (volunteer_target IS NULL OR volunteer_target >= 0),
    donor_target     INTEGER CHECK (donor_target IS NULL OR donor_target >= 0),
    status         VARCHAR(20) NOT NULL DEFAULT 'PLANNED' CHECK (status IN ('PLANNED','REGISTRATION_OPEN','ONGOING','COMPLETED','CANCELLED')),
    created_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (ends_at IS NULL OR ends_at >= starts_at)
);

CREATE TABLE event_registrations (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id          UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id           UUID REFERENCES users(id) ON DELETE RESTRICT,
    donor_profile_id  UUID REFERENCES donor_profiles(id) ON DELETE RESTRICT,
    registration_type VARCHAR(15) NOT NULL CHECK (registration_type IN ('VOLUNTEER','DONOR')),
    status            VARCHAR(20) NOT NULL DEFAULT 'REGISTERED' CHECK (status IN ('REGISTERED','SELECTED','WAITLISTED','REJECTED','ATTENDED','CANCELLED')),
    registered_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((registration_type = 'VOLUNTEER' AND user_id IS NOT NULL AND donor_profile_id IS NULL)
        OR (registration_type = 'DONOR' AND donor_profile_id IS NOT NULL AND user_id IS NULL))
);

CREATE UNIQUE INDEX uq_event_volunteer_registration ON event_registrations (event_id, user_id)
    WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX uq_event_donor_registration ON event_registrations (event_id, donor_profile_id)
    WHERE donor_profile_id IS NOT NULL;

CREATE TABLE meetings (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title           VARCHAR(200) NOT NULL,
    description     TEXT,
    meeting_mode    VARCHAR(10) NOT NULL CHECK (meeting_mode IN ('ONLINE','OFFLINE')),
    meeting_url     TEXT,
    venue           TEXT,
    starts_at       TIMESTAMPTZ NOT NULL,
    is_mandatory    BOOLEAN NOT NULL DEFAULT FALSE,
    created_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((meeting_mode = 'ONLINE' AND meeting_url IS NOT NULL)
        OR (meeting_mode = 'OFFLINE' AND venue IS NOT NULL))
);

CREATE TABLE meeting_attendance (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    meeting_id        UUID NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    user_id           UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    attendance_status VARCHAR(12) NOT NULL CHECK (attendance_status IN ('PRESENT','ABSENT','EXCUSED','LATE')),
    marked_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    marked_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    absence_reason    TEXT,
    UNIQUE (meeting_id, user_id)
);

CREATE TABLE tasks (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id          UUID REFERENCES events(id) ON DELETE SET NULL,
    title             VARCHAR(200) NOT NULL,
    description       TEXT,
    priority          VARCHAR(10) NOT NULL DEFAULT 'NORMAL' CHECK (priority IN ('LOW','NORMAL','HIGH','URGENT')),
    status            VARCHAR(15) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','IN_PROGRESS','COMPLETED','CANCELLED')),
    due_at            TIMESTAMPTZ,
    created_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE task_assignees (
    task_id           UUID NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    user_id           UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    assigned_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    assignment_status VARCHAR(15) NOT NULL DEFAULT 'ASSIGNED' CHECK (assignment_status IN ('ASSIGNED','ACCEPTED','COMPLETED','DECLINED')),
    assigned_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (task_id, user_id)
);

-- -----------------------------------------------------------------------------
-- 7. Notice board and notifications
-- -----------------------------------------------------------------------------
CREATE TABLE notices (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title             VARCHAR(200) NOT NULL,
    body              TEXT NOT NULL,
    attachment_file_id UUID REFERENCES file_assets(id) ON DELETE SET NULL,
    is_pinned         BOOLEAN NOT NULL DEFAULT FALSE,
    is_published      BOOLEAN NOT NULL DEFAULT FALSE,
    published_at      TIMESTAMPTZ,
    expires_at        TIMESTAMPTZ,
    created_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (expires_at IS NULL OR published_at IS NULL OR expires_at > published_at)
);

CREATE TABLE notice_audience_roles (
    notice_id UUID NOT NULL REFERENCES notices(id) ON DELETE CASCADE,
    role_id   SMALLINT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    PRIMARY KEY (notice_id, role_id)
);
-- No audience-role rows means visible to all active YRC users.

CREATE TABLE notifications (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    recipient_user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    notification_type VARCHAR(40) NOT NULL,
    title            VARCHAR(200) NOT NULL,
    body             TEXT NOT NULL,
    reference_type   VARCHAR(40),
    reference_id     UUID,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    read_at          TIMESTAMPTZ,
    push_status      VARCHAR(15) NOT NULL DEFAULT 'PENDING' CHECK (push_status IN ('PENDING','SENT','FAILED','NOT_REQUIRED'))
);

CREATE INDEX idx_notifications_user_unread ON notifications (recipient_user_id, created_at DESC)
    WHERE read_at IS NULL;

CREATE TABLE device_tokens (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_token      TEXT NOT NULL UNIQUE,
    platform          VARCHAR(10) NOT NULL CHECK (platform IN ('ANDROID','IOS','WEB')),
    is_active         BOOLEAN NOT NULL DEFAULT TRUE,
    last_seen_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- -----------------------------------------------------------------------------
-- 8. Audit trail and backup/recovery records
-- -----------------------------------------------------------------------------
CREATE TABLE audit_logs (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_user_id   UUID REFERENCES users(id) ON DELETE SET NULL,
    action          VARCHAR(80) NOT NULL,
    entity_type     VARCHAR(80) NOT NULL,
    entity_id       UUID,
    before_data     JSONB,
    after_data      JSONB,
    ip_address      INET,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_audit_entity ON audit_logs (entity_type, entity_id, created_at DESC);
CREATE INDEX idx_audit_actor ON audit_logs (actor_user_id, created_at DESC);

CREATE TABLE backup_runs (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    backup_type        VARCHAR(20) NOT NULL CHECK (backup_type IN ('SCHEDULED','MANUAL','PRE_RESTORE')),
    status             VARCHAR(15) NOT NULL CHECK (status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED')),
    storage_key        TEXT,
    checksum_sha256    CHAR(64),
    size_bytes         BIGINT CHECK (size_bytes IS NULL OR size_bytes >= 0),
    started_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at       TIMESTAMPTZ,
    triggered_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    error_message      TEXT
);

CREATE TABLE restore_logs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    backup_run_id       UUID NOT NULL REFERENCES backup_runs(id) ON DELETE RESTRICT,
    initiated_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    approved_by_user_id  UUID REFERENCES users(id) ON DELETE RESTRICT,
    status              VARCHAR(15) NOT NULL CHECK (status IN ('REQUESTED','APPROVED','RUNNING','SUCCEEDED','FAILED','REJECTED')),
    reason              TEXT NOT NULL,
    started_at          TIMESTAMPTZ,
    completed_at        TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- -----------------------------------------------------------------------------
-- Implementation notes
-- -----------------------------------------------------------------------------
-- 1. Create the file_assets row for a requisition slip before creating a
--    blood_requests row; requisition_file_id is NOT NULL.
-- 2. Run OCR asynchronously. Save extracted values and per-field confidence in
--    ocr_extractions. Populate the editable request form; the user must confirm
--    or correct fields before submission.
-- 3. When a request_volunteers row is created with participation_source='TAGGED',
--    create a notification for that volunteer in the same transaction/outbox flow.
--    SELF_JOINED rows do not imply a tag notification.
-- 4. All active YRC users can create requests and record donations, subject to
--    the permission map. Tagged volunteers are notified, but requests are not
--    exclusive: other volunteers can still join and arrange donors.
-- 5. A request donor-match row may exist before the donor's full details are
--    captured. Record a donation only after completion; donor identity/contact
--    fields in the donation snapshot are mandatory. A DONATED match must link
--    to a donor_profile_id.
-- 6. For SELF donations, validate donor_profile.person_id = users.person_id for
--    self_donor_user_id. For ARRANGED donations, arranged_by_user_id is required.
-- 7. If an ARRANGED donation photo is uploaded, validate that it was uploaded
--    by arranged_by_user_id. For SELF, validate the uploader is the self donor
--    or an explicitly authorized member recording on their behalf.
-- 8. Calculate interval_months_applied from the active donation_interval_rules
--    when the donation is recorded. Store the value as a snapshot so historical
--    next-date calculations do not silently change if policy changes later.
-- 9. donor_donation_summary gives the latest donation, elapsed time and a
--    configured next date. The date is a tracking estimate, not medical clearance.
-- 10. Domain Leads are the primary owners of request operations (volunteer tagging,
--     donor-match tracking and fulfillment monitoring). Coordinators have the same
--     permissions and may step in across their scope. The role-permission grants
--     enforce both capabilities; operational ownership is assigned to Domain Leads
--     by workflow/UI.
-- 11. Only Domain Leads should perform routine goodies handover/marking. Any
--     higher-role correction/override must be explicit and audited.
-- 12. Store uploaded binaries in private object/file storage, not PostgreSQL
--     bytea fields. Keep storage_key, checksum and metadata in file_assets.
-- 13. Backup files must be encrypted, access-controlled and stored separately
--     from the production database. Periodically test recovery, not just backup.
