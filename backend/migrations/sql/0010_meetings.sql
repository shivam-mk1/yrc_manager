INSERT INTO permissions(permission_key,description) VALUES
 ('meetings.view','View audience-scoped meetings'),('attendance.view_own','View own attendance'),
 ('absence.request','Submit or withdraw own absence requests');
INSERT INTO role_permissions(role_id,permission_key)
 SELECT r.id,p.permission_key FROM roles r CROSS JOIN permissions p
 WHERE p.permission_key IN ('meetings.view','attendance.view_own','absence.request');
ALTER TABLE meetings ADD COLUMN domain_id UUID REFERENCES domains(id) ON DELETE RESTRICT,
 ADD COLUMN ends_at TIMESTAMPTZ,ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 ADD COLUMN status VARCHAR(15) NOT NULL DEFAULT 'LEGACY' CHECK(status IN
 ('LEGACY','DRAFT','SCHEDULED','COMPLETED','CANCELLED')),
 ADD COLUMN cancellation_reason VARCHAR(500),ADD COLUMN updated_at TIMESTAMPTZ,
 ADD COLUMN include_domain_members BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE meetings ALTER COLUMN status SET DEFAULT 'DRAFT';
ALTER TABLE meetings ADD CHECK(ends_at IS NULL OR ends_at>starts_at);
CREATE INDEX idx_meetings_domain_start ON meetings(domain_id,starts_at,id);
CREATE TABLE meeting_audience_domains (
 meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE RESTRICT,
 domain_id UUID NOT NULL REFERENCES domains(id) ON DELETE RESTRICT,PRIMARY KEY(meeting_id,domain_id)
);
CREATE TABLE meeting_audience_roles (
 meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE RESTRICT,
 role_id SMALLINT NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,PRIMARY KEY(meeting_id,role_id)
);
CREATE TABLE meeting_audience_users (
 meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE RESTRICT,
 user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,PRIMARY KEY(meeting_id,user_id)
);
CREATE TABLE meeting_recipients (
 meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE RESTRICT,
 user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 role_snapshot VARCHAR(40) NOT NULL,is_mandatory_snapshot BOOLEAN NOT NULL,
 snapshotted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),PRIMARY KEY(meeting_id,user_id)
);
CREATE INDEX idx_meeting_recipient_user ON meeting_recipients(user_id,meeting_id);
ALTER TABLE meeting_attendance ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0);
CREATE TABLE meeting_activity (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 meeting_id UUID NOT NULL REFERENCES meetings(id) ON DELETE RESTRICT,
 actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 event_type VARCHAR(40) NOT NULL,old_status VARCHAR(20),new_status VARCHAR(20),
 change_reason VARCHAR(500),changed_fields TEXT[] NOT NULL DEFAULT '{}',
 previous_starts_at TIMESTAMPTZ,previous_ends_at TIMESTAMPTZ,
 starts_at TIMESTAMPTZ NOT NULL,ends_at TIMESTAMPTZ NOT NULL,
 version INTEGER NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_meeting_activity ON meeting_activity(meeting_id,id DESC);
CREATE TABLE attendance_history (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 attendance_id UUID NOT NULL REFERENCES meeting_attendance(id) ON DELETE RESTRICT,
 actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 old_status VARCHAR(12),new_status VARCHAR(12) NOT NULL,correction_reason VARCHAR(500),
 version INTEGER NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),UNIQUE(attendance_id,version)
);
CREATE TABLE meeting_absence_requests (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),meeting_id UUID NOT NULL,
 user_id UUID NOT NULL,reason VARCHAR(500) NOT NULL CHECK(length(btrim(reason))>=8),
 status VARCHAR(15) NOT NULL DEFAULT 'REQUESTED' CHECK(status IN
 ('REQUESTED','APPROVED','REJECTED','WITHDRAWN')),
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 decided_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
 decided_at TIMESTAMPTZ,decision_reason VARCHAR(500),UNIQUE(meeting_id,user_id),
 FOREIGN KEY(meeting_id,user_id) REFERENCES meeting_recipients(meeting_id,user_id) ON DELETE RESTRICT,
 CHECK((status IN ('APPROVED','REJECTED') AND decided_by_user_id IS NOT NULL
   AND decided_at IS NOT NULL AND length(btrim(decision_reason))>=8)
   OR (status IN ('REQUESTED','WITHDRAWN') AND decided_by_user_id IS NULL
     AND decided_at IS NULL AND decision_reason IS NULL))
);
CREATE INDEX idx_absence_meeting ON meeting_absence_requests(meeting_id,status,id);
CREATE TABLE absence_history (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 request_id UUID NOT NULL REFERENCES meeting_absence_requests(id) ON DELETE RESTRICT,
 actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 old_status VARCHAR(15),new_status VARCHAR(15) NOT NULL,version INTEGER NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),UNIQUE(request_id,version)
);
CREATE FUNCTION meeting_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.domain_id IS NULL OR NEW.ends_at IS NULL OR NEW.status<>'DRAFT' THEN
   RAISE EXCEPTION 'New meeting requires scope/interval/draft' USING ERRCODE='23514'; END IF;
 ELSE
  IF (NEW.domain_id,NEW.created_by_user_id,NEW.created_at) IS DISTINCT FROM
    (OLD.domain_id,OLD.created_by_user_id,OLD.created_at) OR OLD.status IN ('LEGACY','COMPLETED','CANCELLED') THEN
   RAISE EXCEPTION 'Meeting identity/history immutable' USING ERRCODE='23514'; END IF;
  IF NEW.status<>OLD.status AND NOT ((OLD.status='DRAFT' AND NEW.status='SCHEDULED')
    OR (OLD.status='SCHEDULED' AND NEW.status='COMPLETED') OR NEW.status='CANCELLED') THEN
   RAISE EXCEPTION 'Invalid meeting transition' USING ERRCODE='23514'; END IF;
  IF OLD.status='SCHEDULED' AND (NEW.is_mandatory,NEW.include_domain_members)
    IS DISTINCT FROM (OLD.is_mandatory,OLD.include_domain_members) THEN
   RAISE EXCEPTION 'Meeting obligation snapshot immutable' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF NOT EXISTS(SELECT 1 FROM domains WHERE id=NEW.domain_id AND is_active)
  OR btrim(NEW.title)='' OR NEW.meeting_mode='ONLINE' AND
   COALESCE(NEW.meeting_url,'')!~'^https?://' OR NEW.meeting_mode='OFFLINE' AND
   btrim(COALESCE(NEW.venue,''))='' THEN
  RAISE EXCEPTION 'Invalid meeting scope/mode' USING ERRCODE='23514'; END IF;
 IF NEW.status='CANCELLED' AND length(btrim(COALESCE(NEW.cancellation_reason,'')))<8 THEN
  RAISE EXCEPTION 'Cancellation reason required' USING ERRCODE='23514'; END IF;
 NEW.updated_at=NOW();RETURN NEW;
END; $$;
CREATE TRIGGER meeting_integrity BEFORE INSERT OR UPDATE ON meetings
 FOR EACH ROW EXECUTE FUNCTION meeting_guard();
CREATE FUNCTION meeting_target_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE parent UUID;
BEGIN
 IF TG_OP='UPDATE' AND NEW.meeting_id<>OLD.meeting_id THEN
  RAISE EXCEPTION 'Audience target identity immutable' USING ERRCODE='23514'; END IF;
 parent=CASE WHEN TG_OP='DELETE' THEN OLD.meeting_id ELSE NEW.meeting_id END;
 PERFORM id FROM meetings WHERE id=parent AND status='DRAFT' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Published audience configuration immutable' USING ERRCODE='23514'; END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;RETURN NEW;
END; $$;
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['meeting_audience_domains','meeting_audience_roles','meeting_audience_users'] LOOP
  EXECUTE format('CREATE TRIGGER target_integrity BEFORE INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION meeting_target_guard()',t);
 END LOOP;
END; $$;
CREATE FUNCTION attendance_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM meeting_recipients WHERE meeting_id=NEW.meeting_id AND user_id=NEW.user_id) THEN
  RAISE EXCEPTION 'Attendance recipient required' USING ERRCODE='23514'; END IF;
 IF TG_OP='UPDATE' THEN
  IF (NEW.meeting_id,NEW.user_id) IS DISTINCT FROM (OLD.meeting_id,OLD.user_id) THEN
   RAISE EXCEPTION 'Attendance identity immutable' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF NEW.attendance_status<>'EXCUSED' AND EXISTS(SELECT 1 FROM meetings
   WHERE id=NEW.meeting_id AND starts_at>NOW()) THEN
  RAISE EXCEPTION 'Meeting has not started' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER attendance_integrity BEFORE INSERT OR UPDATE ON meeting_attendance
 FOR EACH ROW EXECUTE FUNCTION attendance_guard();
CREATE FUNCTION absence_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.status<>'REQUESTED' OR NOT EXISTS(SELECT 1 FROM meetings WHERE id=NEW.meeting_id
    AND status='SCHEDULED' AND starts_at>NOW()) THEN
   RAISE EXCEPTION 'Upcoming scheduled meeting required' USING ERRCODE='23514'; END IF;
 ELSE
  IF (NEW.meeting_id,NEW.user_id,NEW.reason,NEW.created_at) IS DISTINCT FROM
     (OLD.meeting_id,OLD.user_id,OLD.reason,OLD.created_at) OR OLD.status<>'REQUESTED'
    OR NEW.status NOT IN ('APPROVED','REJECTED','WITHDRAWN') THEN
   RAISE EXCEPTION 'Invalid absence transition' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER absence_integrity BEFORE INSERT OR UPDATE ON meeting_absence_requests
 FOR EACH ROW EXECUTE FUNCTION absence_guard();
CREATE FUNCTION approved_absence_attendance() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.status='APPROVED' AND NOT EXISTS(SELECT 1 FROM meeting_attendance
   WHERE meeting_id=NEW.meeting_id AND user_id=NEW.user_id AND attendance_status='EXCUSED') THEN
  RAISE EXCEPTION 'Approved absence requires excused attendance' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER absence_attendance AFTER INSERT OR UPDATE ON meeting_absence_requests
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION approved_absence_attendance();
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['meetings','meeting_attendance','meeting_absence_requests'] LOOP
  EXECUTE format('CREATE TRIGGER no_delete BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['meeting_recipients','meeting_activity','attendance_history','absence_history'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END; $$;
CREATE FUNCTION meeting_snapshot_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 PERFORM 1 FROM meetings WHERE id=NEW.meeting_id AND status='DRAFT' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Audience snapshot is closed' USING ERRCODE='23514'; END IF;
 IF NOT EXISTS(SELECT 1 FROM users u JOIN roles r ON r.id=u.role_id WHERE u.id=NEW.user_id
  AND u.is_active AND r.name=NEW.role_snapshot) THEN
  RAISE EXCEPTION 'Invalid audience identity' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER snapshot_insert BEFORE INSERT ON meeting_recipients
 FOR EACH ROW EXECUTE FUNCTION meeting_snapshot_guard();
CREATE FUNCTION attendance_audit_required() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM attendance_history WHERE attendance_id=NEW.id AND version=NEW.version
   AND new_status=NEW.attendance_status AND actor_user_id=NEW.marked_by_user_id
   AND (TG_OP='INSERT' OR length(btrim(correction_reason))>=8)) THEN
  RAISE EXCEPTION 'Audited attendance marking/correction required' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER attendance_history_required AFTER INSERT OR UPDATE ON meeting_attendance
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION attendance_audit_required();
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['meeting_audience_domains','meeting_audience_roles','meeting_audience_users'] LOOP
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END; $$;

CREATE FUNCTION meeting_snapshot_required() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.status='SCHEDULED' AND NOT EXISTS(SELECT 1 FROM meeting_recipients WHERE meeting_id=NEW.id) THEN
  RAISE EXCEPTION 'Scheduled meeting requires audience snapshot' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER meeting_snapshot_required AFTER INSERT OR UPDATE ON meetings
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION meeting_snapshot_required();
