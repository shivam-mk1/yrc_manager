-- Keep completed history intact; inconsistent legacy entries require explicit
-- audited reconciliation, never silent category/snapshot/attribution rewrites.
DO $$ BEGIN
 IF EXISTS (
  SELECT 1 FROM donations d
  JOIN donor_profiles dp ON dp.id=d.donor_profile_id
  JOIN users u ON u.id=d.arranged_by_user_id
  WHERE d.donation_type='ARRANGED' AND dp.person_id=u.person_id
 ) THEN
  RAISE EXCEPTION 'Reconcile existing same-person ARRANGED donations before 0006';
 END IF;
END; $$;

-- Add a guard; do not replace or weaken donation_integrity or its deferred checks.
CREATE FUNCTION enforce_arranged_donor_identity() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE donor_person UUID; arranger_person UUID;
BEGIN
 IF NEW.donation_type='ARRANGED' THEN
  SELECT person_id INTO donor_person FROM donor_profiles
   WHERE id=NEW.donor_profile_id FOR SHARE;
  SELECT person_id INTO arranger_person FROM users
   WHERE id=NEW.arranged_by_user_id FOR SHARE;
  IF donor_person IS NOT NULL AND donor_person=arranger_person THEN
   RAISE EXCEPTION 'ARRANGED donor must differ from arranger' USING ERRCODE='23514';
  END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER arranged_identity_integrity
 BEFORE INSERT OR UPDATE OF donation_type,donor_profile_id,arranged_by_user_id ON donations
 FOR EACH ROW EXECUTE FUNCTION enforce_arranged_donor_identity();
