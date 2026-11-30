INSERT INTO permissions(permission_key,description) VALUES
 ('volunteers.view','View domain volunteer administration'),
 ('volunteers.membership.manage','Manage volunteer domain memberships'),
 ('volunteers.availability.view','View domain volunteer availability'),
 ('volunteers.availability.own','Manage own volunteer availability'),
 ('assignments.own','View own consolidated assignments');
INSERT INTO role_permissions(role_id,permission_key)
 SELECT r.id,p.permission_key FROM roles r CROSS JOIN permissions p
 WHERE (p.permission_key IN ('volunteers.view','volunteers.availability.view')
    AND r.name IN ('Domain Lead','Coordinator','YRC Admin','Super Admin'))
 OR (p.permission_key='volunteers.membership.manage' AND r.name IN ('YRC Admin','Super Admin'))
 OR (p.permission_key='volunteers.availability.own' AND r.name='Volunteer')
 OR p.permission_key='assignments.own';
ALTER TABLE user_domains ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT TRUE,
 ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 ADD COLUMN activated_at TIMESTAMPTZ,
 ADD COLUMN deactivated_at TIMESTAMPTZ,
 ADD COLUMN changed_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT;
CREATE INDEX idx_membership_active ON user_domains(domain_id,is_active,user_id);
CREATE TABLE membership_history (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 user_id UUID NOT NULL, domain_id UUID NOT NULL,
 actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 is_active BOOLEAN NOT NULL, version INTEGER NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 FOREIGN KEY(user_id,domain_id) REFERENCES user_domains(user_id,domain_id) ON DELETE RESTRICT,
 UNIQUE(user_id,domain_id,version)
);
CREATE TABLE volunteer_availability (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 starts_at TIMESTAMPTZ NOT NULL, ends_at TIMESTAMPTZ NOT NULL,
 status VARCHAR(15) NOT NULL CHECK(status IN ('AVAILABLE','UNAVAILABLE','CANCELLED')),
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 CHECK(ends_at>starts_at)
);
CREATE INDEX idx_availability_owner ON volunteer_availability(user_id,starts_at,id);
CREATE TABLE availability_history (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 availability_id UUID NOT NULL REFERENCES volunteer_availability(id) ON DELETE RESTRICT,
 actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 starts_at TIMESTAMPTZ NOT NULL,ends_at TIMESTAMPTZ NOT NULL,status VARCHAR(15) NOT NULL,
 version INTEGER NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 UNIQUE(availability_id,version)
);
CREATE FUNCTION protect_membership() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF (NEW.user_id,NEW.domain_id) IS DISTINCT FROM (OLD.user_id,OLD.domain_id) THEN
  RAISE EXCEPTION 'Membership identity immutable' USING ERRCODE='23514'; END IF;
 NEW.version=OLD.version+1;
 RETURN NEW;
END; $$;
CREATE TRIGGER membership_identity BEFORE UPDATE ON user_domains
 FOR EACH ROW EXECUTE FUNCTION protect_membership();
CREATE FUNCTION validate_availability() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 PERFORM id FROM users WHERE id=NEW.user_id FOR UPDATE;
 IF TG_OP='UPDATE' THEN
  IF NEW.user_id<>OLD.user_id OR NEW.created_at<>OLD.created_at OR OLD.starts_at<=NOW()
    OR OLD.status='CANCELLED' THEN
   RAISE EXCEPTION 'Historical availability immutable' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF NEW.starts_at<=NOW() THEN
  RAISE EXCEPTION 'Availability must be future' USING ERRCODE='23514'; END IF;
 IF NEW.status<>'CANCELLED' AND EXISTS (
  SELECT 1 FROM volunteer_availability a WHERE a.user_id=NEW.user_id AND a.id<>NEW.id
   AND a.status<>'CANCELLED' AND tstzrange(a.starts_at,a.ends_at,'[)') &&
       tstzrange(NEW.starts_at,NEW.ends_at,'[)')) THEN
  RAISE EXCEPTION 'Availability overlap' USING ERRCODE='23514'; END IF;
 NEW.updated_at=NOW(); RETURN NEW;
END; $$;
CREATE TRIGGER availability_integrity BEFORE INSERT OR UPDATE ON volunteer_availability
 FOR EACH ROW EXECUTE FUNCTION validate_availability();
CREATE FUNCTION require_active_participant_membership() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE domain UUID;
BEGIN
 IF TG_OP='INSERT' OR (NEW.tag_active AND NOT OLD.tag_active)
  OR (NEW.participation_status IS DISTINCT FROM OLD.participation_status
      AND NEW.participation_status IN ('ACKNOWLEDGED','WORKING','DONOR_FOUND')) THEN
  SELECT domain_id INTO domain FROM blood_requests WHERE id=NEW.request_id;
  PERFORM 1 FROM user_domains WHERE user_id=NEW.volunteer_user_id
   AND domain_id=domain AND is_active FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Active domain membership required' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER participant_active_membership BEFORE INSERT OR UPDATE ON request_volunteers
 FOR EACH ROW EXECUTE FUNCTION require_active_participant_membership();
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['user_domains','volunteer_availability'] LOOP
  EXECUTE format('CREATE TRIGGER no_delete BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['membership_history','availability_history'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END; $$;
