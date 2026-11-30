-- Preserve0010 and reject inconsistent data rather than fabricating corrections.
ALTER TABLE meeting_absence_requests ADD CONSTRAINT ck_absence_decision_reason
 CHECK(status NOT IN ('APPROVED','REJECTED') OR
  (decision_reason IS NOT NULL AND length(btrim(decision_reason))>=8));
ALTER TABLE meetings ADD CONSTRAINT ck_scoped_meeting_interval
 CHECK(domain_id IS NULL OR ends_at IS NOT NULL);
CREATE FUNCTION protect_attendance_meeting_interval() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF (NEW.starts_at,NEW.ends_at) IS DISTINCT FROM (OLD.starts_at,OLD.ends_at)
  AND EXISTS(SELECT 1 FROM meeting_attendance WHERE meeting_id=OLD.id) THEN
  RAISE EXCEPTION 'Attendance meeting interval immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER historical_meeting_interval BEFORE UPDATE OF starts_at,ends_at ON meetings
 FOR EACH ROW EXECUTE FUNCTION protect_attendance_meeting_interval();
CREATE OR REPLACE FUNCTION meeting_snapshot_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE m meetings%ROWTYPE;
BEGIN
 SELECT * INTO m FROM meetings WHERE id=NEW.meeting_id FOR UPDATE;
 IF NOT FOUND OR m.status<>'DRAFT' THEN
  RAISE EXCEPTION 'Audience snapshot is closed' USING ERRCODE='23514'; END IF;
 IF NEW.is_mandatory_snapshot IS DISTINCT FROM m.is_mandatory OR NOT EXISTS(
   SELECT 1 FROM users u JOIN roles r ON r.id=u.role_id WHERE u.id=NEW.user_id
    AND u.is_active AND r.name=NEW.role_snapshot) THEN
  RAISE EXCEPTION 'Invalid audience identity/obligation' USING ERRCODE='23514'; END IF;
 IF NOT EXISTS(SELECT 1 FROM meeting_audience_users WHERE meeting_id=m.id AND user_id=NEW.user_id)
  AND NOT (m.include_domain_members AND EXISTS(
   SELECT 1 FROM user_domains ud JOIN meeting_audience_domains d ON d.domain_id=ud.domain_id
   JOIN domains active_domain ON active_domain.id=ud.domain_id AND active_domain.is_active
   JOIN users u ON u.id=ud.user_id WHERE d.meeting_id=m.id AND ud.user_id=NEW.user_id AND ud.is_active
   AND (NOT EXISTS(SELECT 1 FROM meeting_audience_roles WHERE meeting_id=m.id)
     OR EXISTS(SELECT 1 FROM meeting_audience_roles WHERE meeting_id=m.id AND role_id=u.role_id)))) THEN
  RAISE EXCEPTION 'Recipient outside configured audience' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
