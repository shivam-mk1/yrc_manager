-- Refinements explained in docs/architecture.md. The supplied baseline is unchanged.
CREATE UNIQUE INDEX uq_users_login_email_normalized ON users (LOWER(BTRIM(login_email)));
ALTER TABLE users ADD CONSTRAINT ck_users_login_normalized
    CHECK (login_email = LOWER(BTRIM(login_email)));
ALTER TABLE people ADD CONSTRAINT ck_people_required_text
    CHECK (BTRIM(full_name) <> '' AND BTRIM(email) <> '' AND BTRIM(phone) <> '');
ALTER TABLE donations ADD CONSTRAINT ck_donation_required_text
    CHECK (BTRIM(donor_name_snapshot) <> '' AND BTRIM(email_snapshot) <> ''
           AND BTRIM(phone_snapshot) <> '');

CREATE TABLE domains (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL UNIQUE CHECK (BTRIM(name) <> ''),
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);
INSERT INTO domains(name) VALUES ('Blood Donation');

CREATE TABLE user_domains (
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    domain_id UUID NOT NULL REFERENCES domains(id) ON DELETE RESTRICT,
    availability_notes VARCHAR(500),
    PRIMARY KEY (user_id, domain_id)
);
CREATE INDEX idx_user_domains_domain ON user_domains(domain_id);

ALTER TABLE blood_requests ADD COLUMN domain_id UUID REFERENCES domains(id) ON DELETE RESTRICT;
UPDATE blood_requests SET domain_id = (SELECT id FROM domains WHERE name = 'Blood Donation');
ALTER TABLE blood_requests ALTER COLUMN domain_id SET NOT NULL;
CREATE INDEX idx_requests_domain_status ON blood_requests(domain_id, status, created_at DESC);

CREATE TABLE auth_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    token_hash CHAR(64) NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    CHECK (expires_at > created_at)
);
CREATE INDEX idx_sessions_user ON auth_sessions(user_id);
CREATE INDEX idx_sessions_expiry ON auth_sessions(expires_at);

CREATE TABLE member_invitations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    login_email VARCHAR(254) NOT NULL CHECK (login_email = LOWER(BTRIM(login_email))),
    role_id SMALLINT NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
    domain_id UUID NOT NULL REFERENCES domains(id) ON DELETE RESTRICT,
    token_hash CHAR(64) NOT NULL UNIQUE,
    invited_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    expires_at TIMESTAMPTZ NOT NULL,
    accepted_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (expires_at > created_at)
);
CREATE UNIQUE INDEX uq_invitation_pending_email ON member_invitations(login_email)
    WHERE accepted_at IS NULL AND revoked_at IS NULL;
CREATE INDEX idx_invitation_issuer ON member_invitations(invited_by_user_id);

-- Keys are SHA-256(normalized email), not plain identifiers or passwords.
CREATE TABLE login_throttles (
    identity_hash CHAR(64) PRIMARY KEY,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    window_started_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO permissions(permission_key, description) VALUES
    ('goodies.view', 'Monitor pending and provided goodies'),
    ('goodies.override', 'Audited administrative correction of goodies status'),
    ('permissions.manage', 'Configure explicit role permission grants');

DELETE FROM role_permissions WHERE permission_key = 'goodies.mark_provided'
    AND role_id IN (SELECT id FROM roles WHERE name <> 'Domain Lead');
INSERT INTO role_permissions(role_id, permission_key)
    SELECT id, 'goodies.view' FROM roles WHERE name <> 'Volunteer';
INSERT INTO role_permissions(role_id, permission_key)
    SELECT id, 'goodies.override' FROM roles WHERE name IN ('Super Admin', 'YRC Admin');
INSERT INTO role_permissions(role_id, permission_key)
    SELECT id, 'permissions.manage' FROM roles WHERE name = 'Super Admin';

CREATE FUNCTION set_updated_at() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at = NOW(); RETURN NEW; END;
$$;
DO $$
DECLARE t TEXT;
BEGIN
  FOREACH t IN ARRAY ARRAY['people','users','donor_profiles','donation_interval_rules',
      'blood_requests','request_volunteers','request_donor_matches','donations','events','tasks']
  LOOP
    EXECUTE format('CREATE TRIGGER update_timestamp BEFORE UPDATE ON %I '
                   'FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t);
  END LOOP;
END;
$$;

-- API audit entries deliberately contain IDs/field names, never credentials or PHI.
CREATE FUNCTION prevent_audit_mutation() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Audit records are append-only'; END;
$$;
CREATE TRIGGER audit_immutable BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();

CREATE INDEX idx_assets_uploader ON file_assets(uploaded_by_user_id);
CREATE INDEX idx_requests_slip ON blood_requests(requisition_file_id);
CREATE INDEX idx_donations_arranger ON donations(arranged_by_user_id);
CREATE INDEX idx_donations_recorder ON donations(recorded_by_user_id);
CREATE INDEX idx_notifications_recipient ON notifications(recipient_user_id);
