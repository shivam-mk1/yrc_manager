INSERT INTO permissions(permission_key,description) VALUES
 ('notices.view','View eligible notices'),('notices.acknowledge','Acknowledge own eligible notices');
INSERT INTO role_permissions(role_id,permission_key)
 SELECT r.id,p.permission_key FROM roles r CROSS JOIN permissions p
 WHERE p.permission_key IN ('notices.view','notices.acknowledge');
ALTER TABLE notices ADD COLUMN domain_id UUID REFERENCES domains(id) ON DELETE RESTRICT,
 ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 ADD COLUMN state VARCHAR(20) NOT NULL DEFAULT 'LEGACY' CHECK(state IN
 ('LEGACY','DRAFT','SCHEDULED','PUBLISHED','EXPIRED','WITHDRAWN','ARCHIVED')),
 ADD COLUMN is_legacy BOOLEAN NOT NULL DEFAULT TRUE,
 ADD COLUMN publish_at TIMESTAMPTZ,
 ADD COLUMN scheduled_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
 ADD COLUMN requires_ack BOOLEAN NOT NULL DEFAULT FALSE,
 ADD COLUMN include_all_active BOOLEAN NOT NULL DEFAULT FALSE,
 ADD COLUMN include_filter_members BOOLEAN NOT NULL DEFAULT TRUE,
 ADD COLUMN attachment_uploaded_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
 ADD COLUMN withdrawal_reason VARCHAR(500), ADD COLUMN updated_at TIMESTAMPTZ,
 ADD COLUMN publish_attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(publish_attempt_count>=0),
 ADD COLUMN publish_max_attempts INTEGER NOT NULL DEFAULT 5 CHECK(publish_max_attempts BETWEEN 1 AND 20),
 ADD COLUMN next_publish_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 ADD COLUMN publish_blocked BOOLEAN NOT NULL DEFAULT FALSE,
 ADD COLUMN last_publish_error VARCHAR(30) CHECK(last_publish_error IN ('NO_RECIPIENTS','PUBLISH_FAILED','AUTHORITY_REVOKED'));
UPDATE notices SET state='PUBLISHED' WHERE is_published;
ALTER TABLE notices ALTER COLUMN state SET DEFAULT 'DRAFT';
ALTER TABLE notices ALTER COLUMN is_legacy SET DEFAULT FALSE;
ALTER TABLE notices ADD CHECK(is_published=(state='PUBLISHED')),
 ADD CHECK(state<>'SCHEDULED' OR (publish_at IS NOT NULL AND scheduled_by_user_id IS NOT NULL)),
 ADD CHECK(is_legacy OR state NOT IN ('PUBLISHED','EXPIRED','WITHDRAWN')
  OR published_at IS NOT NULL OR (state='EXPIRED' AND publish_at IS NOT NULL)),
 ADD CHECK(publish_at IS NULL OR expires_at IS NULL OR expires_at>publish_at);
CREATE INDEX idx_notices_due ON notices(state,publish_at,id);
CREATE INDEX idx_notices_domain ON notices(domain_id,state,created_at DESC,id);
CREATE TABLE notice_audience_domains (
 notice_id UUID NOT NULL REFERENCES notices(id) ON DELETE RESTRICT,
 domain_id UUID NOT NULL REFERENCES domains(id) ON DELETE RESTRICT,PRIMARY KEY(notice_id,domain_id)
);
CREATE TABLE notice_audience_users (
 notice_id UUID NOT NULL REFERENCES notices(id) ON DELETE RESTRICT,
 user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,PRIMARY KEY(notice_id,user_id)
);
CREATE TABLE notice_recipients (
 notice_id UUID NOT NULL REFERENCES notices(id) ON DELETE RESTRICT,
 user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 role_snapshot VARCHAR(40) NOT NULL,requires_ack_snapshot BOOLEAN NOT NULL,
 snapshot_origin VARCHAR(30) NOT NULL DEFAULT 'PUBLICATION'
 CHECK(snapshot_origin IN ('PUBLICATION','LEGACY_CURRENT_ACCESS')),
 snapshotted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),PRIMARY KEY(notice_id,user_id)
);
CREATE INDEX idx_notice_recipient_user ON notice_recipients(user_id,notice_id);
-- Current access import is explicitly not evidence of original historical delivery.
INSERT INTO notice_recipients(notice_id,user_id,role_snapshot,requires_ack_snapshot,snapshot_origin)
 SELECT n.id,u.id,r.name,FALSE,'LEGACY_CURRENT_ACCESS' FROM notices n CROSS JOIN users u
 JOIN roles r ON r.id=u.role_id WHERE n.is_published AND u.is_active AND (
 NOT EXISTS(SELECT 1 FROM notice_audience_roles WHERE notice_id=n.id) OR
 EXISTS(SELECT 1 FROM notice_audience_roles WHERE notice_id=n.id AND role_id=u.role_id));
CREATE TABLE notice_acknowledgements (
 notice_id UUID NOT NULL,user_id UUID NOT NULL,acknowledged_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(notice_id,user_id),FOREIGN KEY(notice_id,user_id)
 REFERENCES notice_recipients(notice_id,user_id) ON DELETE RESTRICT
);
CREATE TABLE notice_history (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 notice_id UUID NOT NULL REFERENCES notices(id) ON DELETE RESTRICT,
 actor_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
 event_type VARCHAR(40) NOT NULL,old_state VARCHAR(20),new_state VARCHAR(20) NOT NULL,
 version INTEGER NOT NULL,changed_fields TEXT[] NOT NULL DEFAULT '{}',
 previous_attachment_id UUID REFERENCES file_assets(id) ON DELETE RESTRICT,
 attachment_id UUID REFERENCES file_assets(id) ON DELETE RESTRICT,
 previous_publish_at TIMESTAMPTZ,publish_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_notice_history ON notice_history(notice_id,id DESC);
CREATE FUNCTION notice_eligible(nid UUID,uid UUID) RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT 1 FROM notices n CROSS JOIN users u WHERE n.id=nid AND u.id=uid AND u.is_active
 AND (n.include_all_active OR EXISTS(SELECT 1 FROM notice_audience_users a WHERE a.notice_id=n.id AND a.user_id=u.id)
 OR (n.include_filter_members AND (
    (n.domain_id IS NULL AND NOT EXISTS(SELECT 1 FROM notice_audience_domains WHERE notice_id=n.id))
    OR EXISTS(SELECT 1 FROM user_domains ud JOIN domains ad ON ad.id=ud.domain_id AND ad.is_active
       WHERE ud.user_id=u.id AND ud.is_active AND (
        EXISTS(SELECT 1 FROM notice_audience_domains d WHERE d.notice_id=n.id AND d.domain_id=ud.domain_id)
        OR (ud.domain_id=n.domain_id AND NOT EXISTS(
          SELECT 1 FROM notice_audience_domains WHERE notice_id=n.id)))))
 AND (NOT EXISTS(SELECT 1 FROM notice_audience_roles WHERE notice_id=n.id)
   OR EXISTS(SELECT 1 FROM notice_audience_roles WHERE notice_id=n.id AND role_id=u.role_id)))))
$$;
CREATE FUNCTION notice_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE a file_assets%ROWTYPE;
BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.state<>'DRAFT' OR NEW.is_legacy THEN
   RAISE EXCEPTION 'New notice starts draft' USING ERRCODE='23514'; END IF;
 ELSE
  IF (NEW.domain_id,NEW.created_by_user_id,NEW.created_at,NEW.is_legacy) IS DISTINCT FROM
     (OLD.domain_id,OLD.created_by_user_id,OLD.created_at,OLD.is_legacy) THEN
   RAISE EXCEPTION 'Notice identity immutable' USING ERRCODE='23514'; END IF;
  IF NEW.state<>OLD.state AND NOT (
    (OLD.state='DRAFT' AND NEW.state IN ('PUBLISHED','SCHEDULED','ARCHIVED'))
    OR (OLD.state='SCHEDULED' AND NEW.state IN ('PUBLISHED','DRAFT','EXPIRED'))
    OR (OLD.state='PUBLISHED' AND NEW.state IN ('WITHDRAWN','EXPIRED'))
    OR (OLD.state IN ('WITHDRAWN','EXPIRED','LEGACY') AND NEW.state='ARCHIVED')) THEN
   RAISE EXCEPTION 'Invalid notice transition' USING ERRCODE='23514'; END IF;
  IF OLD.state<>'DRAFT' AND (NEW.title,NEW.body,NEW.expires_at,NEW.requires_ack,
    NEW.include_all_active,NEW.include_filter_members,NEW.attachment_file_id,NEW.attachment_uploaded_by_user_id)
    IS DISTINCT FROM (OLD.title,OLD.body,OLD.expires_at,OLD.requires_ack,
    OLD.include_all_active,OLD.include_filter_members,OLD.attachment_file_id,OLD.attachment_uploaded_by_user_id) THEN
   RAISE EXCEPTION 'Scheduled/published notice content immutable' USING ERRCODE='23514'; END IF;
  IF OLD.published_at IS NOT NULL AND NEW.published_at IS DISTINCT FROM OLD.published_at THEN
   RAISE EXCEPTION 'Publication time immutable' USING ERRCODE='23514'; END IF;
  IF OLD.state='SCHEDULED' AND NEW.state='PUBLISHED' AND OLD.publish_at>NOW() THEN
   RAISE EXCEPTION 'Scheduled notice is not due' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF btrim(NEW.title)='' OR btrim(NEW.body)='' OR NEW.include_all_active AND NEW.domain_id IS NOT NULL THEN
  RAISE EXCEPTION 'Invalid notice content/scope' USING ERRCODE='23514'; END IF;
 IF NEW.state='EXPIRED' AND (NEW.expires_at IS NULL OR NEW.expires_at>NOW()) THEN
  RAISE EXCEPTION 'Notice is not expired' USING ERRCODE='23514'; END IF;
 IF NEW.state='WITHDRAWN' AND length(btrim(COALESCE(NEW.withdrawal_reason,'')))<8 THEN
  RAISE EXCEPTION 'Withdrawal reason required' USING ERRCODE='23514'; END IF;
 IF TG_OP='INSERT' AND NEW.attachment_file_id IS NOT NULL OR TG_OP='UPDATE'
   AND NEW.attachment_file_id IS DISTINCT FROM OLD.attachment_file_id THEN
  IF NEW.attachment_file_id IS NOT NULL THEN
   SELECT * INTO a FROM file_assets WHERE id=NEW.attachment_file_id FOR SHARE;
   IF a.id IS NULL OR a.asset_type<>'NOTICE_ATTACHMENT' OR a.verified_at IS NULL OR a.sha256 IS NULL
     OR a.uploaded_by_user_id IS DISTINCT FROM NEW.attachment_uploaded_by_user_id THEN
    RAISE EXCEPTION 'Verified owned notice attachment required' USING ERRCODE='23514'; END IF;
  END IF;
 END IF;
 NEW.updated_at=NOW();RETURN NEW;
END; $$;
CREATE TRIGGER notice_integrity BEFORE INSERT OR UPDATE ON notices FOR EACH ROW EXECUTE FUNCTION notice_guard();
CREATE FUNCTION notice_target_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE parent UUID;
BEGIN
 IF TG_OP='UPDATE' AND NEW.notice_id<>OLD.notice_id THEN
  RAISE EXCEPTION 'Target identity immutable' USING ERRCODE='23514'; END IF;
 parent=CASE WHEN TG_OP='DELETE' THEN OLD.notice_id ELSE NEW.notice_id END;
 PERFORM id FROM notices WHERE id=parent AND state='DRAFT' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Notice targeting is frozen' USING ERRCODE='23514'; END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;RETURN NEW;
END; $$;
CREATE FUNCTION notice_snapshot_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE n notices%ROWTYPE;
BEGIN
 SELECT * INTO n FROM notices WHERE id=NEW.notice_id FOR UPDATE;
 IF n.state NOT IN ('DRAFT','SCHEDULED') OR NEW.snapshot_origin<>'PUBLICATION'
  OR NEW.requires_ack_snapshot IS DISTINCT FROM n.requires_ack OR NOT notice_eligible(n.id,NEW.user_id)
  OR NOT EXISTS(SELECT 1 FROM users u JOIN roles r ON r.id=u.role_id
    WHERE u.id=NEW.user_id AND u.is_active AND r.name=NEW.role_snapshot) THEN
  RAISE EXCEPTION 'Invalid notice recipient snapshot' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER notice_snapshot_insert BEFORE INSERT ON notice_recipients
 FOR EACH ROW EXECUTE FUNCTION notice_snapshot_guard();
CREATE FUNCTION notice_publication_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.state IN ('SCHEDULED','PUBLISHED') AND NEW.include_all_active AND (
    EXISTS(SELECT 1 FROM notice_audience_roles WHERE notice_id=NEW.id) OR
    EXISTS(SELECT 1 FROM notice_audience_domains WHERE notice_id=NEW.id) OR
    EXISTS(SELECT 1 FROM notice_audience_users WHERE notice_id=NEW.id)) THEN
  RAISE EXCEPTION 'All-active notice cannot combine target filters' USING ERRCODE='23514'; END IF;
 IF NEW.state='PUBLISHED' AND NOT NEW.is_legacy AND NOT EXISTS(
   SELECT 1 FROM notice_recipients WHERE notice_id=NEW.id) THEN
  RAISE EXCEPTION 'Publication requires recipient snapshot' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER notice_snapshot_required AFTER INSERT OR UPDATE ON notices
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION notice_publication_guard();
CREATE FUNCTION notice_ack_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 PERFORM id FROM notices WHERE id=NEW.notice_id FOR SHARE;
 IF NOT EXISTS(SELECT 1 FROM notices n JOIN notice_recipients r ON r.notice_id=n.id
   WHERE n.id=NEW.notice_id AND r.user_id=NEW.user_id AND r.requires_ack_snapshot
    AND n.state='PUBLISHED' AND (n.expires_at IS NULL OR n.expires_at>NOW())) THEN
  RAISE EXCEPTION 'Eligible active notice required for acknowledgement' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER ack_integrity BEFORE INSERT ON notice_acknowledgements
 FOR EACH ROW EXECUTE FUNCTION notice_ack_guard();
CREATE TRIGGER notice_no_delete BEFORE DELETE ON notices FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();
CREATE TRIGGER notice_no_truncate BEFORE TRUNCATE ON notices FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation();
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['notice_audience_roles','notice_audience_domains','notice_audience_users'] LOOP
  EXECUTE format('CREATE TRIGGER target_integrity BEFORE INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION notice_target_guard()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['notice_recipients','notice_acknowledgements','notice_history'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END; $$;
