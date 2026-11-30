INSERT INTO permissions(permission_key,description) VALUES
 ('notifications.ops','View safe delivery worker health');
INSERT INTO role_permissions(role_id,permission_key)
 SELECT id,'notifications.ops' FROM roles WHERE name='Super Admin';

ALTER TABLE device_tokens ADD COLUMN token_hash CHAR(64),
 ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0);
UPDATE device_tokens SET token_hash=encode(sha256(convert_to(device_token,'UTF8')),'hex');
ALTER TABLE device_tokens ALTER COLUMN token_hash SET NOT NULL;
ALTER TABLE device_tokens ADD UNIQUE(token_hash);
ALTER TABLE device_tokens ADD CONSTRAINT ck_device_digest CHECK
 (token_hash=encode(sha256(convert_to(device_token,'UTF8')),'hex'));
CREATE INDEX idx_device_owner_active ON device_tokens(user_id,is_active,id);
CREATE TABLE device_registration_limits (
 user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,
 attempts INTEGER NOT NULL CHECK(attempts>0), window_started_at TIMESTAMPTZ NOT NULL
);
ALTER TABLE notifications ADD COLUMN dedupe_key VARCHAR(160) UNIQUE;
ALTER TABLE notifications ADD CONSTRAINT uq_notification_recipient UNIQUE(id,recipient_user_id);
CREATE TABLE notification_outbox (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 notification_id UUID NOT NULL UNIQUE,
 recipient_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 event_type VARCHAR(40) NOT NULL,
 dedupe_key VARCHAR(200) NOT NULL UNIQUE,
 status VARCHAR(15) NOT NULL DEFAULT 'PENDING'
   CHECK(status IN ('PENDING','LEASED','RETRY','DISABLED','DELIVERED','DEAD')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count>=0),
 max_attempts INTEGER NOT NULL DEFAULT 5 CHECK(max_attempts BETWEEN 1 AND 20),
 lease_owner UUID, lease_token UUID, lease_expires_at TIMESTAMPTZ,
 last_error_code VARCHAR(40) CHECK(last_error_code IN
  ('PROVIDER_DISABLED','NOT_CONFIGURED','NO_DEVICES','RECIPIENT_INACTIVE','DELIVERY_FAILED',
   'INVALID_TOKEN','LEASE_EXHAUSTED','PROVIDER_AUTH')),
 delivered_at TIMESTAMPTZ,
 FOREIGN KEY(notification_id,recipient_user_id) REFERENCES notifications(id,recipient_user_id)
  ON DELETE RESTRICT,
 CHECK((status='LEASED' AND lease_owner IS NOT NULL AND lease_token IS NOT NULL
   AND lease_expires_at IS NOT NULL) OR (status<>'LEASED' AND lease_owner IS NULL
   AND lease_token IS NULL AND lease_expires_at IS NULL)),
 CHECK((status='DELIVERED')=(delivered_at IS NOT NULL))
);
CREATE INDEX idx_outbox_due ON notification_outbox(status,next_attempt_at,created_at);
CREATE TABLE notification_deliveries (
 outbox_id UUID NOT NULL REFERENCES notification_outbox(id) ON DELETE RESTRICT,
 device_id UUID NOT NULL REFERENCES device_tokens(id) ON DELETE RESTRICT,
 device_version INTEGER NOT NULL CHECK(device_version>0),
 status VARCHAR(10) NOT NULL CHECK(status IN ('SENT','INVALID')),
 completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(outbox_id,device_id,device_version)
);
CREATE FUNCTION validate_delivery_recipient() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM notification_outbox o JOIN device_tokens d
   ON d.user_id=o.recipient_user_id WHERE o.id=NEW.outbox_id AND d.id=NEW.device_id) THEN
  RAISE EXCEPTION 'Delivery recipient mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER delivery_recipient BEFORE INSERT ON notification_deliveries
 FOR EACH ROW EXECUTE FUNCTION validate_delivery_recipient();
CREATE FUNCTION enqueue_notification() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 INSERT INTO notification_outbox(notification_id,recipient_user_id,event_type,dedupe_key)
 VALUES(NEW.id,NEW.recipient_user_id,NEW.notification_type,'notification:'||NEW.id||':push');
 RETURN NEW;
END; $$;
CREATE TRIGGER notification_enqueue AFTER INSERT ON notifications
 FOR EACH ROW EXECUTE FUNCTION enqueue_notification();
CREATE FUNCTION protect_notification_identity() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF (to_jsonb(NEW)-ARRAY['read_at','push_status']) IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['read_at','push_status']) THEN
  RAISE EXCEPTION 'Notification identity/content immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER notification_identity BEFORE UPDATE ON notifications
 FOR EACH ROW EXECUTE FUNCTION protect_notification_identity();
CREATE FUNCTION protect_delivery_identity() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF TG_TABLE_NAME='device_tokens' THEN
  IF (NEW.user_id,NEW.device_token,NEW.token_hash) IS DISTINCT FROM
     (OLD.user_id,OLD.device_token,OLD.token_hash) THEN
   RAISE EXCEPTION 'Device ownership/token immutable' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 ELSE
  IF (NEW.notification_id,NEW.recipient_user_id,NEW.event_type,NEW.dedupe_key,NEW.created_at)
   IS DISTINCT FROM (OLD.notification_id,OLD.recipient_user_id,OLD.event_type,OLD.dedupe_key,OLD.created_at)
   OR OLD.status IN ('DELIVERED','DEAD') THEN
   RAISE EXCEPTION 'Outbox identity/terminal state immutable' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER device_identity BEFORE UPDATE ON device_tokens
 FOR EACH ROW EXECUTE FUNCTION protect_delivery_identity();
CREATE TRIGGER outbox_identity BEFORE UPDATE ON notification_outbox
 FOR EACH ROW EXECUTE FUNCTION protect_delivery_identity();
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['notification_outbox','device_tokens'] LOOP
  EXECUTE format('CREATE TRIGGER no_delete BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['notification_deliveries'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END; $$;
-- Preserve event/recipient/static-text invariants; delivery status is now mutable.
CREATE OR REPLACE FUNCTION enforce_tag_notification() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE event request_activity%ROWTYPE; recipient UUID;
BEGIN
 IF NEW.request_activity_id IS NULL THEN RETURN NEW; END IF;
 SELECT * INTO event FROM request_activity WHERE id=NEW.request_activity_id;
 SELECT volunteer_user_id INTO recipient FROM request_volunteers WHERE id=event.participant_id;
 IF event.event_type NOT IN ('TAGGED','TAG_REMOVED')
  OR NEW.recipient_user_id IS DISTINCT FROM recipient
  OR NEW.reference_id IS DISTINCT FROM event.request_id
  OR NEW.reference_type IS DISTINCT FROM 'BLOOD_REQUEST'
  OR NEW.notification_type IS DISTINCT FROM ('REQUEST_'||event.event_type)
  OR NEW.title IS DISTINCT FROM 'Blood request assignment'
  OR NEW.body IS DISTINCT FROM (CASE WHEN event.event_type='TAGGED'
    THEN 'You have been tagged on a blood request.'
    ELSE 'Your tag on a blood request has been removed.' END) THEN
  RAISE EXCEPTION 'Invalid coordination notification' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
