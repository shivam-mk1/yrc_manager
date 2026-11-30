-- Historical synthetic records at revision 0004, with no invented Phase 3C metadata.
DO $$ DECLARE p UUID; u UUID; dp UUID; dom UUID; f UUID; r UUID; BEGIN
 SELECT id INTO dom FROM domains WHERE name='Blood Donation';
 INSERT INTO people(full_name,email,phone) VALUES
  ('Legacy SQL Person','legacy.3c@example.org','+919777222111') RETURNING id INTO p;
 INSERT INTO users(person_id,role_id,login_email)
  SELECT p,id,'legacy.3c@example.org' FROM roles WHERE name='Volunteer' RETURNING id INTO u;
 INSERT INTO donor_profiles(person_id,blood_group,interval_category)
  VALUES(p,'O+','MALE') RETURNING id INTO dp;
 INSERT INTO file_assets(uploaded_by_user_id,asset_type,storage_key,original_filename,mime_type,
                         size_bytes,sha256,storage_backend,verified_at)
  VALUES(u,'REQUISITION_SLIP',repeat('e',64),'synthetic.png','image/png',1,
         repeat('f',64),'local',NOW()) RETURNING id INTO f;
 INSERT INTO blood_requests(created_by_user_id,requisition_file_id,domain_id,patient_name,
                             required_blood_group,component_type,units_required,hospital_name)
  VALUES(u,f,dom,'Synthetic Patient','B+','RDP',2,'Synthetic Hospital') RETURNING id INTO r;
 INSERT INTO request_donor_matches(request_id,donor_profile_id,arranged_by_user_id)
  VALUES(r,dp,u);
 INSERT INTO donations(donor_profile_id,request_id,donation_type,self_donor_user_id,
  recorded_by_user_id,donation_date,donor_name_snapshot,blood_group_snapshot,
  email_snapshot,phone_snapshot,interval_category_snapshot,interval_months_applied)
 VALUES(dp,r,'SELF',u,u,DATE '2024-01-31','Legacy SQL Person','O+',
        'legacy.3c@example.org','+919777222111','MALE',3),
       (dp,NULL,'SELF',u,u,DATE '2023-12-31','Legacy SQL Person','O+',
        'legacy.3c@example.org','+919777222111','MALE',3);
END; $$;
