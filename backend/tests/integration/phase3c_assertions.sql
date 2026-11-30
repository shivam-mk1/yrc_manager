-- Synthetic SQL-layer regression, also executable in a private PostgreSQL single-user cluster.
DO $$
DECLARE dom UUID; actor UUID; person UUID; donor UUID; slip UUID; req UUID; m UUID;
        donation UUID; other_match UUID; rejected BOOLEAN;
BEGIN
 SELECT id INTO dom FROM domains WHERE name='Blood Donation';
 INSERT INTO people(full_name,email,phone) VALUES
  ('Synthetic SQL Donor','phase3c.sql@example.org','+919111222333') RETURNING id INTO person;
 INSERT INTO users(person_id,role_id,login_email)
  SELECT person,id,'phase3c.sql@example.org' FROM roles WHERE name='Volunteer' RETURNING id INTO actor;
 INSERT INTO donor_profiles(person_id,blood_group,interval_category,domain_id,created_by_user_id)
  VALUES(person,'B+','MALE',dom,actor) RETURNING id INTO donor;
 INSERT INTO file_assets(uploaded_by_user_id,asset_type,storage_key,original_filename,mime_type,
                         size_bytes,sha256,storage_backend,verified_at)
  VALUES(actor,'REQUISITION_SLIP',repeat('c',64),'synthetic.png','image/png',1,
         repeat('d',64),'local',NOW()) RETURNING id INTO slip;
 INSERT INTO blood_requests(created_by_user_id,requisition_file_id,domain_id,patient_name,
                             required_blood_group,component_type,units_required,hospital_name)
  VALUES(actor,slip,dom,'Synthetic Patient','B+','RDP',2,'Synthetic Hospital') RETURNING id INTO req;
 INSERT INTO request_donor_matches(request_id,donor_profile_id,arranged_by_user_id)
  VALUES(req,donor,actor) RETURNING id INTO m;
 INSERT INTO match_activity(match_id,request_id,actor_user_id,event_type,new_status,version)
  VALUES(m,req,actor,'CREATED','IDENTIFIED',1);
 UPDATE request_donor_matches SET match_status='CONTACTED' WHERE id=m;
 INSERT INTO match_activity(match_id,request_id,actor_user_id,event_type,old_status,new_status,version)
  VALUES(m,req,actor,'TRANSITION','IDENTIFIED','CONTACTED',2);
 UPDATE request_donor_matches SET match_status='CONFIRMED' WHERE id=m;
 INSERT INTO match_activity(match_id,request_id,actor_user_id,event_type,old_status,new_status,version)
  VALUES(m,req,actor,'TRANSITION','CONTACTED','CONFIRMED',3);
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;
 rejected=FALSE;
 BEGIN
  UPDATE request_donor_matches SET match_status='DONATED' WHERE id=m;
  INSERT INTO match_activity(match_id,request_id,actor_user_id,event_type,old_status,new_status,version)
   VALUES(m,req,actor,'TRANSITION','CONFIRMED','DONATED',4);
  SET CONSTRAINTS ALL IMMEDIATE;
 EXCEPTION WHEN check_violation THEN rejected=TRUE; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Unbacked DONATED committed'; END IF;
 SET CONSTRAINTS ALL DEFERRED;
 INSERT INTO donations(donor_profile_id,request_id,request_donor_match_id,donation_type,
  self_donor_user_id,recorded_by_user_id,donation_date,domain_id,idempotency_key,
  donor_name_snapshot,blood_group_snapshot,email_snapshot,phone_snapshot,
  interval_category_snapshot,interval_months_applied)
 VALUES(donor,req,m,'SELF',actor,actor,DATE '2024-01-31',dom,gen_random_uuid(),
  'Synthetic SQL Donor','B+','phase3c.sql@example.org','+919111222333','MALE',3)
 RETURNING id INTO donation;
 UPDATE request_donor_matches SET match_status='DONATED' WHERE id=m;
 INSERT INTO match_activity(match_id,request_id,actor_user_id,event_type,old_status,new_status,version)
  VALUES(m,req,actor,'TRANSITION','CONFIRMED','DONATED',4);
 INSERT INTO goodies_events(donation_id,actor_user_id,event_type,new_status,version)
  VALUES(donation,actor,'RECORDED','PENDING',1);
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;
 rejected=FALSE;
 BEGIN
  UPDATE donations SET goodies_status='PROVIDED',goodies_provided_by_user_id=actor,
   goodies_provided_at=NOW() WHERE id=donation;
  SET CONSTRAINTS ALL IMMEDIATE;
 EXCEPTION WHEN check_violation THEN rejected=TRUE; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Goodies without history committed'; END IF;
 SET CONSTRAINTS ALL DEFERRED;
 UPDATE donations SET goodies_status='PROVIDED',goodies_provided_by_user_id=actor,
  goodies_provided_at=NOW() WHERE id=donation;
 INSERT INTO goodies_events(donation_id,actor_user_id,event_type,old_status,new_status,
  provider_id,provided_at,version)
 SELECT id,actor,'PROVIDED','PENDING','PROVIDED',goodies_provided_by_user_id,goodies_provided_at,2
 FROM donations WHERE id=donation;
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;
 UPDATE donations SET goodies_status='PENDING',goodies_provided_by_user_id=NULL,
  goodies_provided_at=NULL WHERE id=donation;
 INSERT INTO goodies_events(donation_id,actor_user_id,event_type,old_status,new_status,
  previous_provider_id,previous_provided_at,reason,version)
 SELECT donation,actor,'OVERRIDE','PROVIDED','PENDING',provider_id,provided_at,
  'Synthetic handover correction',3 FROM goodies_events WHERE donation_id=donation AND version=2;
 SET CONSTRAINTS ALL IMMEDIATE;
 IF NOT EXISTS(SELECT 1 FROM goodies_events WHERE donation_id=donation AND version=3
   AND previous_provider_id=actor AND previous_provided_at IS NOT NULL) THEN
  RAISE EXCEPTION 'Prior goodies attribution lost'; END IF;
 UPDATE donor_profiles SET blood_group='AB-',interval_category='FEMALE' WHERE id=donor;
 UPDATE people SET full_name='Changed Future Name' WHERE id=person;
 UPDATE donation_interval_rules SET interval_months=5 WHERE interval_category='MALE';
 IF NOT EXISTS(SELECT 1 FROM donations WHERE id=donation AND donor_name_snapshot='Synthetic SQL Donor'
   AND blood_group_snapshot='B+' AND interval_months_applied=3) THEN
  RAISE EXCEPTION 'Historical snapshot changed'; END IF;
 rejected=FALSE;
 BEGIN UPDATE donations SET units_donated=2 WHERE id=donation;
 EXCEPTION WHEN check_violation THEN rejected=TRUE; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Donation fact was mutable'; END IF;
 rejected=FALSE;
 BEGIN UPDATE donations SET photo_file_id=slip WHERE id=donation;
 EXCEPTION WHEN check_violation THEN rejected=TRUE; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Wrong photo classification accepted'; END IF;
 rejected=FALSE;
 BEGIN INSERT INTO request_donor_matches(request_id,donor_profile_id,arranged_by_user_id)
  VALUES(req,donor,actor) RETURNING id INTO other_match;
 EXCEPTION WHEN unique_violation THEN rejected=TRUE; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Duplicate active donor match accepted'; END IF;
 rejected=FALSE;
 BEGIN DELETE FROM donations WHERE id=donation;
 EXCEPTION WHEN raise_exception THEN
  IF SQLERRM<>'Audit records are append-only' THEN RAISE; END IF; rejected=TRUE; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Historical donation deleted'; END IF;
 rejected=FALSE;
 BEGIN UPDATE match_activity SET new_status=new_status WHERE match_id=m;
 EXCEPTION WHEN raise_exception THEN
  IF SQLERRM<>'Audit records are append-only' THEN RAISE; END IF; rejected=TRUE; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Match history mutable'; END IF;
 rejected=FALSE;
 BEGIN TRUNCATE goodies_events;
 EXCEPTION WHEN raise_exception THEN
  IF SQLERRM<>'Audit records are append-only' THEN RAISE; END IF; rejected=TRUE; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Goodies history truncated'; END IF;
END; $$;
SELECT 'PHASE3C_SQL_ASSERTIONS_OK' AS verification;
