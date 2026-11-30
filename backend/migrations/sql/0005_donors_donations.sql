-- Design/reconciliation: docs/phase3c-design.md. Never fabricate historical attribution.
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM request_donor_matches m WHERE m.match_status='DONATED'
    AND NOT EXISTS (SELECT 1 FROM donations d WHERE d.request_donor_match_id=m.id))
 OR EXISTS (SELECT 1 FROM donations d JOIN request_donor_matches m ON m.id=d.request_donor_match_id
    WHERE m.match_status<>'DONATED' OR d.request_id IS DISTINCT FROM m.request_id
       OR d.donor_profile_id IS DISTINCT FROM m.donor_profile_id)
 OR EXISTS (SELECT 1 FROM donations d JOIN donor_profiles dp ON dp.id=d.donor_profile_id
    JOIN users u ON u.id=d.self_donor_user_id WHERE d.donation_type='SELF' AND dp.person_id<>u.person_id)
 OR EXISTS (SELECT 1 FROM donations WHERE request_donor_match_id IS NOT NULL
    GROUP BY request_donor_match_id HAVING COUNT(*)>1)
 OR EXISTS (SELECT 1 FROM donations WHERE photo_file_id IS NOT NULL
    GROUP BY photo_file_id HAVING COUNT(*)>1)
 OR EXISTS (SELECT 1 FROM request_donor_matches WHERE donor_profile_id IS NOT NULL
    AND match_status NOT IN ('DECLINED','WITHDRAWN')
    GROUP BY request_id,donor_profile_id HAVING COUNT(*)>1)
 THEN RAISE EXCEPTION 'Reconcile existing donation/match/person relationships before 0005'; END IF;
END; $$;

ALTER TABLE donor_profiles ADD COLUMN domain_id UUID REFERENCES domains(id) ON DELETE RESTRICT,
 ADD COLUMN created_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
 ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT TRUE,
 ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0);
CREATE INDEX idx_donor_domain_active ON donor_profiles(domain_id,is_active);
CREATE INDEX idx_people_normalized_phone ON people(regexp_replace(phone,'[^0-9]','','g'));
ALTER TABLE donations ADD COLUMN domain_id UUID REFERENCES domains(id) ON DELETE RESTRICT,
 ADD COLUMN idempotency_key UUID,
 ADD COLUMN goodies_version INTEGER NOT NULL DEFAULT 1 CHECK(goodies_version>0);
ALTER TABLE donations DISABLE TRIGGER update_timestamp;
UPDATE donations d SET domain_id=r.domain_id FROM blood_requests r WHERE r.id=d.request_id;
ALTER TABLE donations ENABLE TRIGGER update_timestamp;
CREATE UNIQUE INDEX uq_donation_retry ON donations(recorded_by_user_id,idempotency_key)
 WHERE idempotency_key IS NOT NULL;
CREATE UNIQUE INDEX uq_donation_match ON donations(request_donor_match_id)
 WHERE request_donor_match_id IS NOT NULL;
CREATE UNIQUE INDEX uq_donation_photo ON donations(photo_file_id) WHERE photo_file_id IS NOT NULL;
CREATE INDEX idx_donation_scope ON donations(domain_id,donation_date DESC,id);
ALTER TABLE donations DROP CONSTRAINT donations_request_id_fkey;
ALTER TABLE donations ADD FOREIGN KEY(request_id) REFERENCES blood_requests(id) ON DELETE RESTRICT;
ALTER TABLE donations DROP CONSTRAINT donations_request_donor_match_id_fkey;
ALTER TABLE donations ADD FOREIGN KEY(request_donor_match_id) REFERENCES request_donor_matches(id)
 ON DELETE RESTRICT;
ALTER TABLE donations DROP CONSTRAINT donations_photo_file_id_fkey;
ALTER TABLE donations ADD FOREIGN KEY(photo_file_id) REFERENCES file_assets(id) ON DELETE RESTRICT;

ALTER TABLE request_donor_matches ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK(version>0);
ALTER TABLE request_donor_matches ADD CONSTRAINT uq_match_request UNIQUE(id,request_id);
CREATE UNIQUE INDEX uq_active_request_donor ON request_donor_matches(request_id,donor_profile_id)
 WHERE donor_profile_id IS NOT NULL AND match_status NOT IN ('DECLINED','WITHDRAWN');
CREATE TABLE match_activity (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 match_id UUID NOT NULL REFERENCES request_donor_matches(id) ON DELETE RESTRICT,
 request_id UUID NOT NULL REFERENCES blood_requests(id) ON DELETE RESTRICT,
 actor_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
 event_type VARCHAR(20) NOT NULL CHECK(event_type IN ('CREATED','TRANSITION','LEGACY_SNAPSHOT')),
 old_status VARCHAR(20) CHECK(old_status IN ('IDENTIFIED','CONTACTED','CONFIRMED','DONATED','DECLINED','WITHDRAWN')),
 new_status VARCHAR(20) NOT NULL CHECK(new_status IN ('IDENTIFIED','CONTACTED','CONFIRMED','DONATED','DECLINED','WITHDRAWN')),
 version INTEGER NOT NULL CHECK(version>0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), UNIQUE(match_id,version),
 FOREIGN KEY(match_id,request_id) REFERENCES request_donor_matches(id,request_id) ON DELETE RESTRICT,
 CHECK((event_type='LEGACY_SNAPSHOT' AND actor_user_id IS NULL) OR
       (event_type<>'LEGACY_SNAPSHOT' AND actor_user_id IS NOT NULL)),
 CHECK(event_type<>'CREATED' OR (old_status IS NULL AND new_status='IDENTIFIED' AND version=1)),
 CHECK(event_type<>'TRANSITION' OR (old_status IS NOT NULL AND version>1 AND
   ((old_status='IDENTIFIED' AND new_status IN ('CONTACTED','DECLINED','WITHDRAWN')) OR
    (old_status='CONTACTED' AND new_status IN ('CONFIRMED','DECLINED','WITHDRAWN')) OR
    (old_status='CONFIRMED' AND new_status IN ('DONATED','DECLINED','WITHDRAWN')))))
);
INSERT INTO match_activity(match_id,request_id,event_type,new_status,version)
 SELECT id,request_id,'LEGACY_SNAPSHOT',match_status,version FROM request_donor_matches;
CREATE INDEX idx_match_activity ON match_activity(match_id,id DESC);
CREATE TABLE goodies_events (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 donation_id UUID NOT NULL REFERENCES donations(id) ON DELETE RESTRICT,
 actor_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
 event_type VARCHAR(20) NOT NULL CHECK(event_type IN ('RECORDED','PROVIDED','OVERRIDE','LEGACY_SNAPSHOT')),
 old_status VARCHAR(15) CHECK(old_status IN ('PENDING','PROVIDED')),
 new_status VARCHAR(15) NOT NULL CHECK(new_status IN ('PENDING','PROVIDED')),
 previous_provider_id UUID REFERENCES users(id) ON DELETE RESTRICT,
 previous_provided_at TIMESTAMPTZ,
 provider_id UUID REFERENCES users(id) ON DELETE RESTRICT, provided_at TIMESTAMPTZ,
 reason VARCHAR(500), version INTEGER NOT NULL CHECK(version>0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), UNIQUE(donation_id,version),
 CHECK(event_type<>'OVERRIDE' OR (reason IS NOT NULL AND length(BTRIM(reason))>=8)),
 CHECK((new_status='PENDING' AND provider_id IS NULL AND provided_at IS NULL)
    OR (new_status='PROVIDED' AND provider_id IS NOT NULL AND provided_at IS NOT NULL)),
 CHECK((event_type='LEGACY_SNAPSHOT' AND actor_user_id IS NULL) OR
       (event_type<>'LEGACY_SNAPSHOT' AND actor_user_id IS NOT NULL)),
 CHECK(event_type<>'RECORDED' OR (old_status IS NULL AND new_status='PENDING' AND version=1)),
 CHECK(event_type<>'PROVIDED' OR (old_status IS NOT NULL AND old_status='PENDING' AND new_status='PROVIDED'
    AND provider_id=actor_user_id AND version>1)),
 CHECK(event_type<>'OVERRIDE' OR (old_status IS NOT NULL AND old_status='PROVIDED' AND new_status='PENDING'
    AND previous_provider_id IS NOT NULL AND previous_provided_at IS NOT NULL AND version>1))
);
INSERT INTO goodies_events(donation_id,event_type,new_status,provider_id,provided_at,version)
 SELECT id,'LEGACY_SNAPSHOT',goodies_status,goodies_provided_by_user_id,goodies_provided_at,goodies_version
 FROM donations;
CREATE INDEX idx_goodies_events ON goodies_events(donation_id,id DESC);

DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['match_activity','goodies_events'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['donor_profiles','donations','request_donor_matches'] LOOP
  EXECUTE format('CREATE TRIGGER no_delete BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END; $$;
CREATE FUNCTION donor_version_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.person_id<>OLD.person_id OR NEW.domain_id IS DISTINCT FROM OLD.domain_id
    OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id THEN
  RAISE EXCEPTION 'Donor identity ownership is immutable' USING ERRCODE='23514'; END IF;
 NEW.version=OLD.version+1; RETURN NEW;
END; $$;
CREATE TRIGGER donor_version BEFORE UPDATE ON donor_profiles FOR EACH ROW EXECUTE FUNCTION donor_version_guard();

CREATE FUNCTION match_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.match_status<>'IDENTIFIED' OR NEW.donor_profile_id IS NULL THEN
   RAISE EXCEPTION 'Match starts identified with a donor' USING ERRCODE='23514'; END IF;
  PERFORM 1 FROM donor_profiles WHERE id=NEW.donor_profile_id AND is_active FOR SHARE;
  IF NOT FOUND THEN
   RAISE EXCEPTION 'Active matching donor required' USING ERRCODE='23514'; END IF;
 ELSE
  IF (NEW.request_id,NEW.donor_profile_id,NEW.arranged_by_user_id) IS DISTINCT FROM
     (OLD.request_id,OLD.donor_profile_id,OLD.arranged_by_user_id) THEN
   RAISE EXCEPTION 'Match identity is immutable' USING ERRCODE='23514'; END IF;
  IF NOT ((OLD.match_status='IDENTIFIED' AND NEW.match_status IN ('CONTACTED','DECLINED','WITHDRAWN'))
   OR (OLD.match_status='CONTACTED' AND NEW.match_status IN ('CONFIRMED','DECLINED','WITHDRAWN'))
   OR (OLD.match_status='CONFIRMED' AND NEW.match_status IN ('DONATED','DECLINED','WITHDRAWN'))) THEN
   RAISE EXCEPTION 'Invalid match transition' USING ERRCODE='23514'; END IF;
  NEW.version=OLD.version+1;
 END IF;
 IF NOT EXISTS(SELECT 1 FROM blood_requests WHERE id=NEW.request_id
    AND status IN ('OPEN','IN_PROGRESS','PARTIALLY_FULFILLED')) THEN
  RAISE EXCEPTION 'Request not eligible for matching' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER match_integrity BEFORE INSERT OR UPDATE ON request_donor_matches
 FOR EACH ROW EXECUTE FUNCTION match_guard();

CREATE FUNCTION donation_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE profile donor_profiles%ROWTYPE; person people%ROWTYPE; self_person UUID;
        rule donation_interval_rules%ROWTYPE; match request_donor_matches%ROWTYPE;
BEGIN
 IF TG_OP='UPDATE' THEN
  IF (to_jsonb(NEW)-ARRAY['updated_at','photo_file_id','goodies_status','goodies_provided_by_user_id','goodies_provided_at','goodies_version'])
   IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['updated_at','photo_file_id','goodies_status','goodies_provided_by_user_id','goodies_provided_at','goodies_version']) THEN
   RAISE EXCEPTION 'Completed donation is immutable' USING ERRCODE='23514'; END IF;
  IF OLD.photo_file_id IS NOT NULL AND NEW.photo_file_id IS DISTINCT FROM OLD.photo_file_id THEN
   RAISE EXCEPTION 'Donation photo cannot be replaced' USING ERRCODE='23514'; END IF;
  NEW.goodies_version=OLD.goodies_version;
  IF (NEW.goodies_status,NEW.goodies_provided_by_user_id,NEW.goodies_provided_at) IS DISTINCT FROM
     (OLD.goodies_status,OLD.goodies_provided_by_user_id,OLD.goodies_provided_at) THEN
   IF NEW.goodies_status=OLD.goodies_status THEN
    RAISE EXCEPTION 'Use an audited reset before redistributing' USING ERRCODE='23514'; END IF;
   NEW.goodies_version=OLD.goodies_version+1;
  END IF;
 ELSE
  SELECT * INTO profile FROM donor_profiles WHERE id=NEW.donor_profile_id FOR SHARE;
  SELECT * INTO person FROM people WHERE id=profile.person_id FOR SHARE;
  IF NOT profile.is_active OR profile.id IS NULL OR NEW.domain_id IS NULL
      OR NOT EXISTS(SELECT 1 FROM domains WHERE id=NEW.domain_id AND is_active) THEN
   RAISE EXCEPTION 'Active donor and domain required' USING ERRCODE='23514'; END IF;
  IF NEW.donation_date>(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kolkata')::DATE THEN
   RAISE EXCEPTION 'Completed date is in the future' USING ERRCODE='23514'; END IF;
  IF (NEW.donor_name_snapshot,NEW.blood_group_snapshot,NEW.is_student_snapshot,NEW.roll_number_snapshot,
      NEW.email_snapshot,NEW.phone_snapshot,NEW.interval_category_snapshot) IS DISTINCT FROM
     (person.full_name,profile.blood_group,person.is_student,person.roll_number,
      person.email,person.phone,profile.interval_category) THEN
   RAISE EXCEPTION 'Donation snapshot must match donor identity' USING ERRCODE='23514'; END IF;
  SELECT * INTO rule FROM donation_interval_rules WHERE interval_category=profile.interval_category
   AND is_active FOR SHARE;
  IF rule.interval_category IS NULL OR NEW.interval_months_applied IS DISTINCT FROM rule.interval_months
    OR (profile.interval_category='UNSPECIFIED' AND rule.interval_months IS NOT NULL)
    OR (profile.interval_category<>'UNSPECIFIED' AND rule.interval_months IS NULL) THEN
   RAISE EXCEPTION 'Active interval rule required' USING ERRCODE='23514'; END IF;
  IF NEW.donation_type='SELF' THEN
   SELECT person_id INTO self_person FROM users WHERE id=NEW.self_donor_user_id;
   IF self_person IS DISTINCT FROM profile.person_id OR NEW.recorded_by_user_id<>NEW.self_donor_user_id THEN
    RAISE EXCEPTION 'Self donor identity mismatch' USING ERRCODE='23514'; END IF;
  ELSIF NEW.arranged_by_user_id IS DISTINCT FROM NEW.recorded_by_user_id THEN
   RAISE EXCEPTION 'Arranger must be recorder' USING ERRCODE='23514';
  END IF;
  IF NEW.goodies_status<>'PENDING' OR NEW.goodies_version<>1 THEN
   RAISE EXCEPTION 'Donation starts pending' USING ERRCODE='23514'; END IF;
  IF NEW.request_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM blood_requests
     WHERE id=NEW.request_id AND domain_id=NEW.domain_id) THEN
   RAISE EXCEPTION 'Donation request domain mismatch' USING ERRCODE='23514'; END IF;
  IF NEW.request_donor_match_id IS NOT NULL THEN
   SELECT * INTO match FROM request_donor_matches WHERE id=NEW.request_donor_match_id FOR UPDATE;
   IF match.id IS NULL OR match.match_status<>'CONFIRMED'
    OR NEW.request_id IS DISTINCT FROM match.request_id
    OR NEW.donor_profile_id IS DISTINCT FROM match.donor_profile_id THEN
    RAISE EXCEPTION 'Confirmed matching donor/request required' USING ERRCODE='23514'; END IF;
  END IF;
 END IF;
 IF NEW.photo_file_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM file_assets WHERE id=NEW.photo_file_id
    AND asset_type='DONATION_PHOTO' AND verified_at IS NOT NULL
    AND uploaded_by_user_id=NEW.recorded_by_user_id) THEN
  RAISE EXCEPTION 'Verified recorder photo required' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER donation_integrity BEFORE INSERT OR UPDATE ON donations
 FOR EACH ROW EXECUTE FUNCTION donation_guard();

CREATE FUNCTION completed_match_check() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE match_id UUID; m request_donor_matches%ROWTYPE; n BIGINT;
BEGIN
 IF TG_TABLE_NAME='donations' THEN match_id=NEW.request_donor_match_id; ELSE match_id=NEW.id; END IF;
 IF match_id IS NULL THEN RETURN NULL; END IF;
 SELECT * INTO m FROM request_donor_matches WHERE id=match_id;
 SELECT COUNT(*) INTO n FROM donations WHERE request_donor_match_id=match_id;
 IF (m.match_status='DONATED' AND n<>1) OR (m.match_status<>'DONATED' AND n<>0)
  OR EXISTS(SELECT 1 FROM donations WHERE request_donor_match_id=match_id
   AND (request_id IS DISTINCT FROM m.request_id OR donor_profile_id IS DISTINCT FROM m.donor_profile_id)) THEN
  RAISE EXCEPTION 'Donation and match must complete together' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER donation_match_commit AFTER INSERT OR UPDATE ON donations
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION completed_match_check();
CREATE CONSTRAINT TRIGGER match_donation_commit AFTER INSERT OR UPDATE ON request_donor_matches
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION completed_match_check();

CREATE FUNCTION donation_history_check() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE d donations%ROWTYPE;
BEGIN
 SELECT * INTO d FROM donations WHERE id=NEW.id;
 IF NOT EXISTS(SELECT 1 FROM goodies_events WHERE donation_id=d.id AND version=d.goodies_version
  AND new_status=d.goodies_status AND provider_id IS NOT DISTINCT FROM d.goodies_provided_by_user_id
  AND provided_at IS NOT DISTINCT FROM d.goodies_provided_at) THEN
  RAISE EXCEPTION 'Goodies event must commit with its state' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER goodies_history_commit AFTER INSERT OR UPDATE ON donations
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION donation_history_check();
CREATE FUNCTION match_history_check() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE m request_donor_matches%ROWTYPE;
BEGIN
 SELECT * INTO m FROM request_donor_matches WHERE id=NEW.id;
 IF NOT EXISTS(SELECT 1 FROM match_activity WHERE match_id=m.id AND request_id=m.request_id
    AND version=m.version AND new_status=m.match_status) THEN
  RAISE EXCEPTION 'Match activity must commit with status' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER match_history_commit AFTER INSERT OR UPDATE ON request_donor_matches
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION match_history_check();

CREATE FUNCTION event_chain_check() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='match_activity' THEN
  IF NOT EXISTS(SELECT 1 FROM request_donor_matches WHERE id=NEW.match_id AND version>=NEW.version)
   OR (NEW.event_type='TRANSITION' AND NOT EXISTS(SELECT 1 FROM match_activity
       WHERE match_id=NEW.match_id AND version=NEW.version-1 AND new_status=NEW.old_status)) THEN
   RAISE EXCEPTION 'Match event chain mismatch' USING ERRCODE='23514'; END IF;
 ELSE
  IF NOT EXISTS(SELECT 1 FROM donations WHERE id=NEW.donation_id AND goodies_version>=NEW.version)
   OR (NEW.event_type IN ('PROVIDED','OVERRIDE') AND NOT EXISTS(SELECT 1 FROM goodies_events
       WHERE donation_id=NEW.donation_id AND version=NEW.version-1 AND new_status=NEW.old_status
         AND provider_id IS NOT DISTINCT FROM NEW.previous_provider_id
         AND provided_at IS NOT DISTINCT FROM NEW.previous_provided_at)) THEN
   RAISE EXCEPTION 'Goodies event chain mismatch' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER match_event_chain AFTER INSERT ON match_activity
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION event_chain_check();
CREATE CONSTRAINT TRIGGER goodies_event_chain AFTER INSERT ON goodies_events
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION event_chain_check();
