ALTER TABLE audit_logs ADD COLUMN domain_id UUID REFERENCES domains(id) ON DELETE RESTRICT;
CREATE INDEX idx_audit_domain_cursor ON audit_logs(domain_id,id DESC);
CREATE INDEX idx_audit_action_time ON audit_logs(action,created_at,id DESC);
CREATE INDEX idx_notice_report_time ON notices(domain_id,published_at,id);
ALTER TABLE backup_runs ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 ADD COLUMN is_legacy BOOLEAN NOT NULL DEFAULT TRUE,
 ADD COLUMN request_key UUID UNIQUE,ADD COLUMN queued_at TIMESTAMPTZ,
 ADD COLUMN lease_owner UUID,ADD COLUMN lease_token UUID,ADD COLUMN lease_expires_at TIMESTAMPTZ,
 ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count>=0),
 ADD COLUMN max_attempts INTEGER NOT NULL DEFAULT 3 CHECK(max_attempts BETWEEN 1 AND 10),
 ADD COLUMN next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 ADD COLUMN source_revision VARCHAR(32),ADD COLUMN source_schema VARCHAR(63),
 ADD COLUMN storage_backend VARCHAR(10) CHECK(storage_backend IN ('local','s3')),
 ADD COLUMN storage_namespace CHAR(64),
 ADD COLUMN encryption_algorithm VARCHAR(20) CHECK(encryption_algorithm='AES256_GCM'),
 ADD COLUMN encryption_key_id VARCHAR(64),ADD COLUMN verified_at TIMESTAMPTZ,
 ADD COLUMN retired_at TIMESTAMPTZ,ADD COLUMN safe_error_code VARCHAR(40),
 ADD COLUMN restore_request_id UUID REFERENCES restore_logs(id) ON DELETE RESTRICT;
ALTER TABLE backup_runs ALTER COLUMN is_legacy SET DEFAULT FALSE;
ALTER TABLE backup_runs ALTER COLUMN queued_at SET DEFAULT NOW();
ALTER TABLE backup_runs DROP CONSTRAINT backup_runs_status_check;
ALTER TABLE backup_runs ADD CHECK(status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','RETIRING','RETIRED')),
 ADD CHECK(is_legacy OR (request_key IS NOT NULL AND queued_at IS NOT NULL)),
 ADD CHECK(is_legacy OR ((status='RUNNING' AND lease_owner IS NOT NULL AND lease_token IS NOT NULL
   AND lease_expires_at IS NOT NULL) OR (status<>'RUNNING' AND lease_owner IS NULL
    AND lease_token IS NULL AND lease_expires_at IS NULL))),
 ADD CHECK(is_legacy OR ((backup_type='PRE_RESTORE')=(restore_request_id IS NOT NULL)));
CREATE UNIQUE INDEX uq_restore_prebackup ON backup_runs(restore_request_id) WHERE restore_request_id IS NOT NULL;
CREATE INDEX idx_backup_due ON backup_runs(status,next_attempt_at,queued_at);
ALTER TABLE restore_logs ALTER COLUMN status TYPE VARCHAR(20);
ALTER TABLE restore_logs DROP CONSTRAINT restore_logs_status_check;
ALTER TABLE restore_logs ADD CHECK(status IN ('REQUESTED','APPROVED','PRE_BACKUP','RUNNING',
 'STAGED','SUCCEEDED','FAILED','REJECTED','BLOCKED'));
ALTER TABLE restore_logs ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 ADD COLUMN is_legacy BOOLEAN NOT NULL DEFAULT TRUE,ADD COLUMN approval_reason VARCHAR(500),
 ADD COLUMN approved_at TIMESTAMPTZ,ADD COLUMN pre_backup_run_id UUID REFERENCES backup_runs(id) ON DELETE RESTRICT,
 ADD COLUMN lease_owner UUID,ADD COLUMN lease_token UUID,ADD COLUMN lease_expires_at TIMESTAMPTZ,
 ADD COLUMN source_revision VARCHAR(32),ADD COLUMN validated_revision VARCHAR(32),
 ADD COLUMN staging_verified_at TIMESTAMPTZ,ADD COLUMN staging_checks JSONB,ADD COLUMN safe_error_code VARCHAR(40),
 ADD COLUMN request_key UUID UNIQUE;
ALTER TABLE restore_logs ALTER COLUMN is_legacy SET DEFAULT FALSE;
ALTER TABLE restore_logs ADD CHECK(is_legacy OR (length(btrim(reason))>=8 AND request_key IS NOT NULL)),
 ADD CHECK(is_legacy OR ((status='RUNNING' AND lease_owner IS NOT NULL AND lease_token IS NOT NULL
    AND lease_expires_at IS NOT NULL) OR (status<>'RUNNING' AND lease_owner IS NULL
     AND lease_token IS NULL AND lease_expires_at IS NULL)));
CREATE INDEX idx_restore_jobs ON restore_logs(status,created_at,id);
CREATE TABLE backup_schedules (
 name VARCHAR(40) PRIMARY KEY,interval_hours INTEGER NOT NULL CHECK(interval_hours BETWEEN 1 AND 8784),
 next_due_at TIMESTAMPTZ NOT NULL,retention_days INTEGER CHECK(retention_days BETWEEN 1 AND 36500),
 enabled BOOLEAN NOT NULL DEFAULT TRUE,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE backup_worker_health (
 worker_id UUID PRIMARY KEY,last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 state VARCHAR(20) NOT NULL CHECK(state IN ('READY','BUSY','DISABLED','CONFIG_ERROR')),
 safe_error_code VARCHAR(40)
);
CREATE TABLE backup_activity (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 backup_run_id UUID NOT NULL REFERENCES backup_runs(id) ON DELETE RESTRICT,
 actor_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,event_type VARCHAR(40) NOT NULL,
 old_status VARCHAR(20),new_status VARCHAR(20) NOT NULL,version INTEGER NOT NULL,
 safe_error_code VARCHAR(40),created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_backup_activity ON backup_activity(backup_run_id,id DESC);
CREATE TABLE restore_activity (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 restore_id UUID NOT NULL REFERENCES restore_logs(id) ON DELETE RESTRICT,
 actor_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,event_type VARCHAR(40) NOT NULL,
 old_status VARCHAR(20),new_status VARCHAR(20) NOT NULL,version INTEGER NOT NULL,
 safe_error_code VARCHAR(40),created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_restore_activity ON restore_activity(restore_id,id DESC);
CREATE FUNCTION recovery_admin(uid UUID) RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT 1 FROM users u JOIN roles r ON r.id=u.role_id
  JOIN role_permissions rp ON rp.role_id=r.id WHERE u.id=uid AND u.is_active
   AND r.name='Super Admin' AND rp.permission_key='backup.manage')
$$;
CREATE FUNCTION backup_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.is_legacy OR NEW.status<>'QUEUED' THEN
   RAISE EXCEPTION 'New backup starts queued' USING ERRCODE='23514'; END IF;
  IF NEW.backup_type='MANUAL' AND NOT recovery_admin(NEW.triggered_by_user_id) THEN
   RAISE EXCEPTION 'Authorized backup requester required' USING ERRCODE='23514'; END IF;
  IF NEW.backup_type='SCHEDULED' AND NEW.triggered_by_user_id IS NOT NULL THEN
   RAISE EXCEPTION 'Scheduled job has no fabricated actor' USING ERRCODE='23514'; END IF;
  IF NEW.backup_type='PRE_RESTORE' AND NOT EXISTS(SELECT 1 FROM restore_logs r
    WHERE r.id=NEW.restore_request_id AND r.status='APPROVED'
    AND r.initiated_by_user_id=NEW.triggered_by_user_id) THEN
   RAISE EXCEPTION 'Authorized pre-backup context required' USING ERRCODE='23514'; END IF;
 ELSE
  IF OLD.is_legacy OR (NEW.backup_type,NEW.request_key,NEW.triggered_by_user_id,NEW.queued_at,
    NEW.restore_request_id,NEW.is_legacy) IS DISTINCT FROM
   (OLD.backup_type,OLD.request_key,OLD.triggered_by_user_id,OLD.queued_at,OLD.restore_request_id,OLD.is_legacy)
   OR OLD.status IN ('FAILED','RETIRED') THEN
   RAISE EXCEPTION 'Backup identity/history immutable' USING ERRCODE='23514'; END IF;
  IF NEW.status<>OLD.status AND NOT ((OLD.status='QUEUED' AND NEW.status='RUNNING')
    OR (OLD.status='RUNNING' AND NEW.status IN ('QUEUED','SUCCEEDED','FAILED'))
    OR (OLD.status='SUCCEEDED' AND NEW.status='RETIRING')
    OR (OLD.status='RETIRING' AND NEW.status='RETIRED')) THEN
   RAISE EXCEPTION 'Invalid backup transition' USING ERRCODE='23514'; END IF;
  IF OLD.status IN ('SUCCEEDED','RETIRING') AND
    (to_jsonb(NEW)-ARRAY['status','retired_at','version']) IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['status','retired_at','version']) THEN
   RAISE EXCEPTION 'Verified backup metadata immutable' USING ERRCODE='23514'; END IF;
  IF OLD.status='RUNNING' AND NEW.status='RUNNING' AND
    (NEW.lease_owner,NEW.lease_token) IS DISTINCT FROM (OLD.lease_owner,OLD.lease_token) THEN
   RAISE EXCEPTION 'Lease identity immutable' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF NEW.status='SUCCEEDED' AND (NEW.storage_key IS NULL OR NEW.checksum_sha256 IS NULL
   OR NEW.checksum_sha256!~'^[0-9a-f]{64}$' OR NEW.size_bytes IS NULL OR NEW.size_bytes<36
   OR NEW.storage_namespace IS NULL OR NEW.storage_namespace!~'^[0-9a-f]{64}$'
   OR NEW.encryption_algorithm IS DISTINCT FROM 'AES256_GCM' OR NEW.encryption_key_id IS NULL
   OR btrim(NEW.encryption_key_id)='' OR NEW.verified_at IS NULL OR NEW.storage_backend IS NULL
   OR NEW.source_revision IS NULL OR NEW.source_schema IS NULL OR NEW.completed_at IS NULL) THEN
  RAISE EXCEPTION 'Verified encrypted backup metadata required' USING ERRCODE='23514'; END IF;
 IF NEW.status='RETIRING' AND EXISTS(SELECT 1 FROM restore_logs WHERE
   (backup_run_id=NEW.id OR pre_backup_run_id=NEW.id)
   AND status IN ('REQUESTED','APPROVED','PRE_BACKUP','RUNNING')) THEN
  RAISE EXCEPTION 'Active restore protects backup retention' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER backup_integrity BEFORE INSERT OR UPDATE ON backup_runs
 FOR EACH ROW EXECUTE FUNCTION backup_guard();
CREATE FUNCTION restore_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE source backup_runs%ROWTYPE;pre backup_runs%ROWTYPE;
BEGIN
 SELECT * INTO source FROM backup_runs WHERE id=NEW.backup_run_id FOR SHARE;
 IF TG_OP='INSERT' THEN
  IF NEW.is_legacy OR NEW.status<>'REQUESTED' OR NOT recovery_admin(NEW.initiated_by_user_id)
    OR source.status<>'SUCCEEDED' OR source.verified_at IS NULL
    OR source.encryption_algorithm IS DISTINCT FROM 'AES256_GCM' THEN
   RAISE EXCEPTION 'Authorized verified restore source required' USING ERRCODE='23514'; END IF;
 ELSE
  IF OLD.is_legacy OR (NEW.backup_run_id,NEW.initiated_by_user_id,NEW.reason,NEW.created_at,
    NEW.request_key,NEW.is_legacy) IS DISTINCT FROM (OLD.backup_run_id,OLD.initiated_by_user_id,
    OLD.reason,OLD.created_at,OLD.request_key,OLD.is_legacy)
    OR OLD.status IN ('STAGED','SUCCEEDED','FAILED','REJECTED','BLOCKED') THEN
   RAISE EXCEPTION 'Restore identity/history immutable' USING ERRCODE='23514'; END IF;
  IF NEW.status<>OLD.status AND NOT ((OLD.status='REQUESTED' AND NEW.status IN ('APPROVED','REJECTED'))
   OR (OLD.status='APPROVED' AND NEW.status IN ('PRE_BACKUP','BLOCKED'))
   OR (OLD.status='PRE_BACKUP' AND NEW.status IN ('RUNNING','FAILED','BLOCKED'))
   OR (OLD.status='RUNNING' AND NEW.status IN ('STAGED','FAILED','BLOCKED'))) THEN
   RAISE EXCEPTION 'Invalid restore transition' USING ERRCODE='23514'; END IF;
  IF OLD.approved_by_user_id IS NOT NULL AND
    (NEW.approved_by_user_id,NEW.approved_at,NEW.approval_reason) IS DISTINCT FROM
    (OLD.approved_by_user_id,OLD.approved_at,OLD.approval_reason) THEN
   RAISE EXCEPTION 'Approval attribution immutable' USING ERRCODE='23514'; END IF;
  IF OLD.status='RUNNING' AND NEW.status='RUNNING' AND
    (NEW.lease_owner,NEW.lease_token) IS DISTINCT FROM (OLD.lease_owner,OLD.lease_token) THEN
   RAISE EXCEPTION 'Restore lease immutable' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF NEW.status IN ('APPROVED','PRE_BACKUP','RUNNING','STAGED','REJECTED') AND (
   NEW.approved_by_user_id IS NULL OR NEW.approved_by_user_id=NEW.initiated_by_user_id
   OR NEW.approved_at IS NULL OR NEW.approval_reason IS NULL OR length(btrim(NEW.approval_reason))<8
   OR NOT recovery_admin(NEW.approved_by_user_id)) THEN
  RAISE EXCEPTION 'Distinct authorized approval required' USING ERRCODE='23514'; END IF;
 IF NEW.status IN ('APPROVED','PRE_BACKUP','RUNNING','STAGED') AND
   (NOT recovery_admin(NEW.initiated_by_user_id) OR source.status<>'SUCCEEDED' OR source.verified_at IS NULL) THEN
  RAISE EXCEPTION 'Restore authority/source revoked' USING ERRCODE='23514'; END IF;
 IF NEW.status IN ('PRE_BACKUP','RUNNING','STAGED') THEN
  SELECT * INTO pre FROM backup_runs WHERE id=NEW.pre_backup_run_id FOR SHARE;
  IF pre.id IS NULL OR pre.backup_type<>'PRE_RESTORE' OR pre.restore_request_id IS DISTINCT FROM NEW.id THEN
   RAISE EXCEPTION 'Linked pre-restore backup required' USING ERRCODE='23514'; END IF;
  IF NEW.status IN ('RUNNING','STAGED') AND (pre.status<>'SUCCEEDED' OR pre.verified_at IS NULL
    OR pre.encryption_algorithm IS DISTINCT FROM 'AES256_GCM') THEN
   RAISE EXCEPTION 'Successful encrypted pre-backup required' USING ERRCODE='23514'; END IF;
 END IF;
 IF NEW.status='STAGED' AND (NEW.staging_verified_at IS NULL
   OR NEW.source_revision IS DISTINCT FROM source.source_revision
   OR NEW.staging_checks IS DISTINCT FROM '{"live":200,"ready":200,"unauthenticated":401}'::jsonb
   OR NEW.validated_revision IS NULL
   OR NEW.validated_revision IS DISTINCT FROM (SELECT version_num FROM alembic_version)) THEN
  RAISE EXCEPTION 'Actual staging revision/health verification required' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER restore_integrity BEFORE INSERT OR UPDATE ON restore_logs
 FOR EACH ROW EXECUTE FUNCTION restore_guard();
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['backup_runs','restore_logs'] LOOP
  EXECUTE format('CREATE TRIGGER no_delete BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['backup_activity','restore_activity'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END; $$;

CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_logs
 FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation();
