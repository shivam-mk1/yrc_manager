INSERT INTO permissions(permission_key,description) VALUES
 ('events.view','View domain events'),('events.register','Register self for events'),
 ('events.allocations.respond','Respond to own event allocations'),
 ('tasks.view','View scoped or own tasks'),('tasks.respond','Respond to own task assignments');
INSERT INTO role_permissions(role_id,permission_key)
 SELECT r.id,p.permission_key FROM roles r CROSS JOIN permissions p
 WHERE p.permission_key IN ('events.view','tasks.view')
 OR (r.name='Volunteer' AND p.permission_key IN
 ('events.register','events.allocations.respond','tasks.respond'));
ALTER TABLE events ADD COLUMN domain_id UUID REFERENCES domains(id) ON DELETE RESTRICT,
 ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 ADD COLUMN registration_opens_at TIMESTAMPTZ, ADD COLUMN registration_closes_at TIMESTAMPTZ,
 ADD COLUMN cancellation_reason VARCHAR(500);
ALTER TABLE events DROP CONSTRAINT events_status_check;
ALTER TABLE events ADD CHECK(status IN ('PLANNED','REGISTRATION_OPEN','REGISTRATION_CLOSED',
 'ONGOING','COMPLETED','CANCELLED'));
ALTER TABLE events ADD CHECK(registration_closes_at IS NULL OR
 (registration_opens_at<registration_closes_at AND registration_closes_at<=starts_at));
CREATE INDEX idx_events_domain_time ON events(domain_id,starts_at,id);
ALTER TABLE event_registrations ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 ADD COLUMN registered_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT;
ALTER TABLE tasks ADD COLUMN domain_id UUID REFERENCES domains(id) ON DELETE RESTRICT,
 ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 ADD COLUMN cancellation_reason VARCHAR(500);
CREATE INDEX idx_tasks_domain_due ON tasks(domain_id,due_at,id);
ALTER TABLE task_assignees ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0);
ALTER TABLE task_assignees DROP CONSTRAINT task_assignees_assignment_status_check;
ALTER TABLE task_assignees ADD CHECK(assignment_status IN
 ('ASSIGNED','ACCEPTED','COMPLETED','DECLINED','CANCELLED'));
CREATE TABLE event_allocations (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),event_id UUID NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
 registration_id UUID NOT NULL REFERENCES event_registrations(id) ON DELETE RESTRICT,
 user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 responsibility VARCHAR(150) NOT NULL CHECK(btrim(responsibility)<>''),
 starts_at TIMESTAMPTZ NOT NULL,ends_at TIMESTAMPTZ NOT NULL CHECK(ends_at>starts_at),
 status VARCHAR(15) NOT NULL DEFAULT 'ASSIGNED' CHECK(status IN
 ('ASSIGNED','ACCEPTED','DECLINED','COMPLETED','CANCELLED')),
 assigned_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_allocations_user_time ON event_allocations(user_id,starts_at,id);
CREATE INDEX idx_allocations_event ON event_allocations(event_id,status,id);
CREATE TABLE event_activity (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 event_id UUID NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
 actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 subject_type VARCHAR(20) NOT NULL CHECK(subject_type IN ('EVENT','REGISTRATION','ALLOCATION')),
 subject_id UUID NOT NULL,event_type VARCHAR(40) NOT NULL,
 old_status VARCHAR(25),new_status VARCHAR(25),version INTEGER NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_event_activity ON event_activity(event_id,id DESC);
CREATE TABLE task_activity (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 task_id UUID NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
 actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 target_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,event_type VARCHAR(40) NOT NULL,
 old_status VARCHAR(20),new_status VARCHAR(20),version INTEGER NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_task_activity ON task_activity(task_id,id DESC);
CREATE FUNCTION event_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.domain_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM domains WHERE id=NEW.domain_id AND is_active) THEN
  RAISE EXCEPTION 'Active event domain required' USING ERRCODE='23514'; END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.domain_id IS NULL OR NEW.status<>'PLANNED' OR NEW.registration_opens_at IS NULL
    OR NEW.registration_closes_at IS NULL OR NEW.ends_at IS NULL THEN
   RAISE EXCEPTION 'New event requires domain/window and initial state' USING ERRCODE='23514'; END IF;
 ELSE
  IF (NEW.domain_id,NEW.created_by_user_id,NEW.created_at) IS DISTINCT FROM
     (OLD.domain_id,OLD.created_by_user_id,OLD.created_at) OR OLD.status IN ('CANCELLED','COMPLETED') THEN
   RAISE EXCEPTION 'Event identity/history immutable' USING ERRCODE='23514'; END IF;
  IF NEW.status<>OLD.status AND NOT ((OLD.status='PLANNED' AND NEW.status='REGISTRATION_OPEN')
   OR (OLD.status='REGISTRATION_OPEN' AND NEW.status='REGISTRATION_CLOSED')
   OR (OLD.status='REGISTRATION_CLOSED' AND NEW.status='ONGOING')
   OR (OLD.status='ONGOING' AND NEW.status='COMPLETED') OR NEW.status='CANCELLED') THEN
   RAISE EXCEPTION 'Invalid event transition' USING ERRCODE='23514'; END IF;
  IF OLD.status='ONGOING' AND (NEW.title,NEW.starts_at,NEW.ends_at,NEW.venue)
     IS DISTINCT FROM (OLD.title,OLD.starts_at,OLD.ends_at,OLD.venue) THEN
   RAISE EXCEPTION 'Started event details immutable' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF NEW.status='CANCELLED' AND length(btrim(COALESCE(NEW.cancellation_reason,'')))<8 THEN
  RAISE EXCEPTION 'Cancellation reason required' USING ERRCODE='23514'; END IF;
 IF NEW.volunteer_target IS NOT NULL AND NEW.volunteer_target <
   (SELECT count(*) FROM event_registrations WHERE event_id=NEW.id
     AND registration_type='VOLUNTEER' AND status IN ('REGISTERED','SELECTED','ATTENDED'))
 OR NEW.donor_target IS NOT NULL AND NEW.donor_target <
   (SELECT count(*) FROM event_registrations WHERE event_id=NEW.id
     AND registration_type='DONOR' AND status IN ('REGISTERED','SELECTED','ATTENDED')) THEN
  RAISE EXCEPTION 'Capacity below reserved registrations' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER event_integrity BEFORE INSERT OR UPDATE ON events FOR EACH ROW EXECUTE FUNCTION event_guard();
CREATE FUNCTION registration_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE e events%ROWTYPE; cap INTEGER;
BEGIN
 SELECT * INTO e FROM events WHERE id=NEW.event_id FOR UPDATE;
 IF TG_OP='UPDATE' THEN
  IF (NEW.event_id,NEW.user_id,NEW.donor_profile_id,NEW.registration_type,NEW.registered_by_user_id,NEW.registered_at)
   IS DISTINCT FROM (OLD.event_id,OLD.user_id,OLD.donor_profile_id,OLD.registration_type,OLD.registered_by_user_id,OLD.registered_at)
   OR NOT ((OLD.status='REGISTERED' AND NEW.status IN ('SELECTED','WAITLISTED','REJECTED','CANCELLED'))
   OR (OLD.status='WAITLISTED' AND NEW.status IN ('SELECTED','REJECTED','CANCELLED'))
   OR (OLD.status='SELECTED' AND NEW.status IN ('ATTENDED','CANCELLED'))) THEN
   RAISE EXCEPTION 'Invalid registration transition' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 ELSE
  IF e.status<>'REGISTRATION_OPEN' OR NOW()<e.registration_opens_at OR NOW()>=e.registration_closes_at
   OR NEW.status NOT IN ('REGISTERED','WAITLISTED') THEN
   RAISE EXCEPTION 'Registration is closed' USING ERRCODE='23514'; END IF;
 END IF;
 IF NEW.status='ATTENDED' AND e.status NOT IN ('ONGOING','COMPLETED') THEN
  RAISE EXCEPTION 'Attendance requires started event' USING ERRCODE='23514'; END IF;
 IF NEW.status NOT IN ('CANCELLED','REJECTED') AND e.status='CANCELLED' THEN
  RAISE EXCEPTION 'Cancelled event' USING ERRCODE='23514'; END IF;
 IF NEW.registration_type='VOLUNTEER' AND NEW.status IN ('REGISTERED','SELECTED','WAITLISTED') THEN
  PERFORM 1 FROM users u JOIN roles r ON r.id=u.role_id JOIN user_domains ud ON ud.user_id=u.id
   WHERE u.id=NEW.user_id AND u.is_active AND r.name='Volunteer'
    AND ud.domain_id=e.domain_id AND ud.is_active FOR SHARE OF u,ud;
  IF NOT FOUND THEN RAISE EXCEPTION 'Active domain volunteer required' USING ERRCODE='23514'; END IF;
 END IF;
 IF NEW.registration_type='DONOR' AND NEW.status IN ('REGISTERED','SELECTED','WAITLISTED')
  AND NOT EXISTS(SELECT 1 FROM donor_profiles WHERE id=NEW.donor_profile_id AND is_active) THEN
  RAISE EXCEPTION 'Active donor required' USING ERRCODE='23514'; END IF;
 cap=CASE WHEN NEW.registration_type='VOLUNTEER' THEN e.volunteer_target ELSE e.donor_target END;
 IF NEW.status IN ('REGISTERED','SELECTED','ATTENDED') AND cap IS NOT NULL AND cap<=
  (SELECT count(*) FROM event_registrations WHERE event_id=NEW.event_id AND id<>NEW.id
    AND registration_type=NEW.registration_type AND status IN ('REGISTERED','SELECTED','ATTENDED')) THEN
  RAISE EXCEPTION 'Registration capacity exceeded' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER registration_integrity BEFORE INSERT OR UPDATE ON event_registrations
 FOR EACH ROW EXECUTE FUNCTION registration_guard();
CREATE FUNCTION allocation_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE e events%ROWTYPE;
BEGIN
 SELECT * INTO e FROM events WHERE id=NEW.event_id FOR UPDATE;
 PERFORM id FROM users WHERE id=NEW.user_id FOR UPDATE;
 IF TG_OP='UPDATE' THEN
  IF (NEW.event_id,NEW.registration_id,NEW.user_id,NEW.starts_at,NEW.ends_at,NEW.responsibility,NEW.assigned_by_user_id)
   IS DISTINCT FROM (OLD.event_id,OLD.registration_id,OLD.user_id,OLD.starts_at,OLD.ends_at,OLD.responsibility,OLD.assigned_by_user_id)
   OR NOT ((OLD.status='ASSIGNED' AND NEW.status IN ('ACCEPTED','DECLINED','CANCELLED'))
   OR (OLD.status='ACCEPTED' AND NEW.status IN ('COMPLETED','CANCELLED'))) THEN
   RAISE EXCEPTION 'Invalid allocation transition' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 ELSIF NEW.status<>'ASSIGNED' THEN
  RAISE EXCEPTION 'Allocation starts assigned' USING ERRCODE='23514'; END IF;
 IF NEW.status IN ('ASSIGNED','ACCEPTED') THEN
  IF e.status IN ('CANCELLED','COMPLETED') OR NOT EXISTS (
    SELECT 1 FROM event_registrations r JOIN user_domains ud ON ud.user_id=r.user_id
    JOIN users u ON u.id=r.user_id WHERE r.id=NEW.registration_id AND r.event_id=NEW.event_id
    AND r.user_id=NEW.user_id AND r.registration_type='VOLUNTEER' AND r.status='SELECTED'
    AND ud.domain_id=e.domain_id AND ud.is_active AND u.is_active) THEN
   RAISE EXCEPTION 'Selected active registration required' USING ERRCODE='23514'; END IF;
  IF NEW.starts_at<e.starts_at OR NEW.ends_at>e.ends_at OR EXISTS (
   SELECT 1 FROM event_allocations a WHERE a.user_id=NEW.user_id AND a.id<>NEW.id
    AND a.status IN ('ASSIGNED','ACCEPTED')
    AND tstzrange(a.starts_at,a.ends_at,'[)') && tstzrange(NEW.starts_at,NEW.ends_at,'[)')) THEN
   RAISE EXCEPTION 'Invalid/conflicting allocation shift' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER allocation_integrity BEFORE INSERT OR UPDATE ON event_allocations
 FOR EACH ROW EXECUTE FUNCTION allocation_guard();
CREATE FUNCTION task_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.domain_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM domains WHERE id=NEW.domain_id AND is_active) THEN
  RAISE EXCEPTION 'Active task domain required' USING ERRCODE='23514'; END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.domain_id IS NULL OR NEW.status<>'OPEN' THEN
   RAISE EXCEPTION 'New task requires domain/initial state' USING ERRCODE='23514'; END IF;
 ELSE
  IF (NEW.domain_id,NEW.event_id,NEW.created_by_user_id,NEW.created_at) IS DISTINCT FROM
    (OLD.domain_id,OLD.event_id,OLD.created_by_user_id,OLD.created_at)
   OR OLD.status IN ('COMPLETED','CANCELLED') THEN
   RAISE EXCEPTION 'Task identity/history immutable' USING ERRCODE='23514'; END IF;
  IF NEW.status<>OLD.status AND NOT ((OLD.status='OPEN' AND NEW.status IN ('IN_PROGRESS','CANCELLED'))
    OR (OLD.status='IN_PROGRESS' AND NEW.status IN ('COMPLETED','CANCELLED'))) THEN
   RAISE EXCEPTION 'Invalid task transition' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF NEW.event_id IS NOT NULL AND NOT EXISTS(
  SELECT 1 FROM events WHERE id=NEW.event_id AND domain_id=NEW.domain_id) THEN
  RAISE EXCEPTION 'Task event domain mismatch' USING ERRCODE='23514'; END IF;
 IF NEW.status='CANCELLED' AND length(btrim(COALESCE(NEW.cancellation_reason,'')))<8 THEN
  RAISE EXCEPTION 'Cancellation reason required' USING ERRCODE='23514'; END IF;
 IF NEW.status='COMPLETED' AND EXISTS(SELECT 1 FROM task_assignees WHERE task_id=NEW.id
    AND assignment_status IN ('ASSIGNED','ACCEPTED')) THEN
  RAISE EXCEPTION 'Pending assignees remain' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER task_integrity BEFORE INSERT OR UPDATE ON tasks FOR EACH ROW EXECUTE FUNCTION task_guard();
CREATE FUNCTION assignee_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE t tasks%ROWTYPE;
BEGIN
 SELECT * INTO t FROM tasks WHERE id=NEW.task_id FOR UPDATE;
 IF TG_OP='UPDATE' THEN
  IF (NEW.task_id,NEW.user_id) IS DISTINCT FROM (OLD.task_id,OLD.user_id)
   OR NOT ((OLD.assignment_status='ASSIGNED' AND NEW.assignment_status IN ('ACCEPTED','DECLINED','CANCELLED'))
    OR (OLD.assignment_status='ACCEPTED' AND NEW.assignment_status IN ('COMPLETED','CANCELLED'))
    OR (OLD.assignment_status IN ('DECLINED','CANCELLED') AND NEW.assignment_status='ASSIGNED')) THEN
   RAISE EXCEPTION 'Invalid task assignment transition' USING ERRCODE='23514'; END IF;
  IF NEW.assignment_status<>'ASSIGNED' AND (NEW.assigned_by_user_id,NEW.assigned_at)
     IS DISTINCT FROM (OLD.assigned_by_user_id,OLD.assigned_at) THEN
   RAISE EXCEPTION 'Assignment attribution immutable' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 ELSIF NEW.assignment_status<>'ASSIGNED' THEN
  RAISE EXCEPTION 'Assignment starts assigned' USING ERRCODE='23514'; END IF;
 IF NEW.assignment_status IN ('ASSIGNED','ACCEPTED') THEN
  PERFORM 1 FROM user_domains ud JOIN users u ON u.id=ud.user_id JOIN roles r ON r.id=u.role_id
   WHERE u.id=NEW.user_id AND u.is_active AND r.name='Volunteer'
    AND ud.domain_id=t.domain_id AND ud.is_active FOR SHARE OF u,ud;
  IF NOT FOUND OR t.status IN ('COMPLETED','CANCELLED') THEN
   RAISE EXCEPTION 'Active domain volunteer/open task required' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER assignee_integrity BEFORE INSERT OR UPDATE ON task_assignees
 FOR EACH ROW EXECUTE FUNCTION assignee_guard();
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['events','event_registrations','event_allocations','tasks','task_assignees'] LOOP
  EXECUTE format('CREATE TRIGGER no_delete BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['event_activity','task_activity'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END; $$;
