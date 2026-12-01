ALTER TABLE file_assets DROP CONSTRAINT file_assets_storage_backend_check;
ALTER TABLE file_assets ADD CHECK(storage_backend IN ('local','s3','cloudinary'));
ALTER TABLE file_assets DROP CONSTRAINT file_assets_asset_type_check;
ALTER TABLE file_assets ADD CHECK(asset_type IN ('REQUISITION_SLIP','DONATION_PHOTO',
 'NOTICE_ATTACHMENT','EVENT_ATTACHMENT','OTHER','DONOR_IMAGE'));
ALTER TABLE file_assets ADD COLUMN cloudinary_public_id TEXT UNIQUE,
 ADD COLUMN secure_url TEXT UNIQUE,ADD COLUMN image_width INTEGER,ADD COLUMN image_height INTEGER;
ALTER TABLE file_assets ADD CHECK(
 (storage_backend='cloudinary' AND asset_type IN ('REQUISITION_SLIP','DONOR_IMAGE')
  AND cloudinary_public_id IS NOT NULL AND cloudinary_public_id ~ '^yrc/(donor-images|requisition-pages)/[0-9a-f]{64}$'
  AND secure_url IS NOT NULL AND secure_url ~ '^https://res[.]cloudinary[.]com/[A-Za-z0-9_-]+/image/upload/v[0-9]+/yrc/(donor-images|requisition-pages)/[0-9a-f]{64}[.]png$'
  AND secure_url LIKE ('%/' || cloudinary_public_id || '.png')
  AND ((asset_type='REQUISITION_SLIP' AND cloudinary_public_id ~ '^yrc/requisition-pages/')
   OR (asset_type='DONOR_IMAGE' AND cloudinary_public_id ~ '^yrc/donor-images/'))
  AND mime_type='image/png' AND verified_at IS NOT NULL
  AND image_width IS NOT NULL AND image_height IS NOT NULL AND image_width>0 AND image_height>0 AND image_width::bigint*image_height<=16000000)
 OR (storage_backend IS DISTINCT FROM 'cloudinary' AND cloudinary_public_id IS NULL
     AND secure_url IS NULL AND image_width IS NULL AND image_height IS NULL));
DROP INDEX uq_verified_requisition_digest;
CREATE UNIQUE INDEX uq_verified_requisition_digest ON file_assets(uploaded_by_user_id,sha256)
 WHERE asset_type='REQUISITION_SLIP' AND verified_at IS NOT NULL AND storage_backend<>'cloudinary';
CREATE TABLE requisition_documents (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 blood_request_id UUID UNIQUE REFERENCES blood_requests(id) ON DELETE RESTRICT,
 uploaded_by_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 original_filename VARCHAR(255) NOT NULL,original_mime_type VARCHAR(120) NOT NULL,
 original_size BIGINT NOT NULL CHECK(original_size>0),source_sha256 CHAR(64),
 page_count INTEGER CHECK(page_count BETWEEN 1 AND 10),
 storage_mode VARCHAR(20) NOT NULL CHECK(storage_mode IN ('PUBLIC_IMAGES','LEGACY_PRIVATE')),
 legacy_file_id UUID REFERENCES file_assets(id) ON DELETE RESTRICT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 CHECK(storage_mode<>'PUBLIC_IMAGES' OR (source_sha256 IS NOT NULL
  AND source_sha256~'^[0-9a-f]{64}$' AND page_count IS NOT NULL AND legacy_file_id IS NULL)),
 CHECK(storage_mode<>'LEGACY_PRIVATE' OR legacy_file_id IS NOT NULL)
);
CREATE UNIQUE INDEX uq_public_requisition_source ON requisition_documents(uploaded_by_user_id,source_sha256)
 WHERE storage_mode='PUBLIC_IMAGES';
CREATE INDEX idx_requisition_document_owner ON requisition_documents(uploaded_by_user_id,created_at,id);
CREATE TABLE requisition_document_pages (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 document_id UUID NOT NULL REFERENCES requisition_documents(id) ON DELETE RESTRICT,
 file_asset_id UUID NOT NULL UNIQUE REFERENCES file_assets(id) ON DELETE RESTRICT,
 page_number INTEGER NOT NULL CHECK(page_number BETWEEN 1 AND 10),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),UNIQUE(document_id,page_number)
);
ALTER TABLE blood_requests ADD COLUMN requisition_document_id UUID UNIQUE
 REFERENCES requisition_documents(id) ON DELETE RESTRICT;
ALTER TABLE ocr_extractions ADD COLUMN requisition_document_id UUID UNIQUE
 REFERENCES requisition_documents(id) ON DELETE RESTRICT,ADD COLUMN page_results JSONB;
INSERT INTO requisition_documents(blood_request_id,uploaded_by_user_id,original_filename,
 original_mime_type,original_size,source_sha256,page_count,storage_mode,legacy_file_id)
 SELECT r.id,f.uploaded_by_user_id,f.original_filename,f.mime_type,f.size_bytes,f.sha256,
 CASE WHEN f.mime_type IN ('image/png','image/jpeg') THEN 1 ELSE NULL END,'LEGACY_PRIVATE',f.id
 FROM blood_requests r JOIN file_assets f ON f.id=r.requisition_file_id;
INSERT INTO requisition_document_pages(document_id,file_asset_id,page_number)
 SELECT id,legacy_file_id,1 FROM requisition_documents WHERE page_count=1;
-- Only suspend the timestamp trigger for this atomic metadata backfill.
-- All ownership/requisition security triggers remain enabled.
ALTER TABLE blood_requests DISABLE TRIGGER update_timestamp;
UPDATE blood_requests r SET requisition_document_id=d.id FROM requisition_documents d
 WHERE d.blood_request_id=r.id AND EXISTS(SELECT 1 FROM file_assets f
 WHERE f.id=r.requisition_file_id AND f.asset_type='REQUISITION_SLIP' AND f.verified_at IS NOT NULL AND f.uploaded_by_user_id=r.created_by_user_id);
ALTER TABLE blood_requests ENABLE TRIGGER update_timestamp;
CREATE FUNCTION protect_requisition_document() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF (to_jsonb(NEW)-'blood_request_id') IS DISTINCT FROM (to_jsonb(OLD)-'blood_request_id')
  OR (OLD.blood_request_id IS NOT NULL AND NEW.blood_request_id IS DISTINCT FROM OLD.blood_request_id) THEN
  RAISE EXCEPTION 'Document identity immutable' USING ERRCODE='23514'; END IF; RETURN NEW;
END $$;
CREATE TRIGGER document_immutable BEFORE UPDATE ON requisition_documents
 FOR EACH ROW EXECUTE FUNCTION protect_requisition_document();
CREATE FUNCTION check_public_document(did UUID) RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE d requisition_documents%ROWTYPE;cnt INTEGER;total INTEGER;anchor UUID;
BEGIN
 SELECT * INTO d FROM requisition_documents WHERE id=did;
 IF NOT FOUND OR d.storage_mode<>'PUBLIC_IMAGES' THEN RETURN; END IF;
 SELECT COUNT(*) INTO cnt FROM requisition_document_pages p JOIN file_assets f ON f.id=p.file_asset_id
 WHERE p.document_id=did AND f.storage_backend='cloudinary' AND f.verified_at IS NOT NULL
 AND f.asset_type='REQUISITION_SLIP' AND f.uploaded_by_user_id=d.uploaded_by_user_id
 AND f.cloudinary_public_id ~ '^yrc/requisition-pages/' AND p.page_number<=d.page_count;
 SELECT COUNT(*) INTO total FROM requisition_document_pages WHERE document_id=did;
 IF cnt<>d.page_count OR total<>d.page_count THEN RAISE EXCEPTION 'Complete ordered verified pages required' USING ERRCODE='23514'; END IF;
 SELECT file_asset_id INTO anchor FROM requisition_document_pages WHERE document_id=did AND page_number=1;
 IF d.blood_request_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM blood_requests r
   JOIN ocr_extractions o ON o.id=r.ocr_extraction_id WHERE r.id=d.blood_request_id
   AND r.created_by_user_id=d.uploaded_by_user_id AND r.requisition_document_id=did
   AND r.requisition_file_id=anchor AND o.requisition_document_id=did AND o.file_asset_id=anchor) THEN
  RAISE EXCEPTION 'Request document identity mismatch' USING ERRCODE='23514'; END IF;
END $$;
CREATE FUNCTION public_document_check() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF TG_TABLE_NAME='requisition_documents' THEN
  PERFORM check_public_document(NEW.id);
 ELSE PERFORM check_public_document(NEW.document_id); END IF;
 RETURN NEW; END $$;
CREATE CONSTRAINT TRIGGER complete_document AFTER INSERT OR UPDATE ON requisition_documents
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public_document_check();
CREATE CONSTRAINT TRIGGER complete_pages AFTER INSERT ON requisition_document_pages
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public_document_check();
CREATE FUNCTION request_document_check() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE d requisition_documents%ROWTYPE;
BEGIN
 IF NEW.requisition_document_id IS NOT NULL THEN
  SELECT * INTO d FROM requisition_documents WHERE id=NEW.requisition_document_id;
  IF d.blood_request_id IS DISTINCT FROM NEW.id OR d.uploaded_by_user_id<>NEW.created_by_user_id THEN
   RAISE EXCEPTION 'Request document identity mismatch' USING ERRCODE='23514'; END IF;
  IF d.storage_mode='LEGACY_PRIVATE' AND d.legacy_file_id IS DISTINCT FROM NEW.requisition_file_id THEN
   RAISE EXCEPTION 'Legacy document mismatch' USING ERRCODE='23514'; END IF;
  IF d.storage_mode='PUBLIC_IMAGES' THEN
   PERFORM check_public_document(d.id);
   IF d.blood_request_id IS DISTINCT FROM NEW.id THEN
    RAISE EXCEPTION 'Document must belong to request' USING ERRCODE='23514'; END IF;
  END IF;
 ELSIF EXISTS(SELECT 1 FROM file_assets WHERE id=NEW.requisition_file_id AND storage_backend='cloudinary') THEN
  RAISE EXCEPTION 'Public requisition requires document' USING ERRCODE='23514';
 END IF; RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER request_document_integrity AFTER INSERT OR UPDATE ON blood_requests
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION request_document_check();
CREATE FUNCTION ocr_document_check() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.requisition_document_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM requisition_document_pages
   WHERE document_id=NEW.requisition_document_id AND page_number=1 AND file_asset_id=NEW.file_asset_id) THEN
  RAISE EXCEPTION 'OCR document anchor mismatch' USING ERRCODE='23514'; END IF;
 IF TG_OP='UPDATE' AND NEW.requisition_document_id IS DISTINCT FROM OLD.requisition_document_id THEN
  RAISE EXCEPTION 'OCR document identity immutable' USING ERRCODE='23514'; END IF; RETURN NEW;
END $$;
CREATE TRIGGER ocr_document_identity BEFORE INSERT OR UPDATE ON ocr_extractions
 FOR EACH ROW EXECUTE FUNCTION ocr_document_check();
ALTER TABLE donor_profiles ADD COLUMN image_file_id UUID UNIQUE REFERENCES file_assets(id) ON DELETE RESTRICT;
CREATE TABLE donor_image_history (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 donor_profile_id UUID NOT NULL REFERENCES donor_profiles(id) ON DELETE RESTRICT,
 actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
 old_file_id UUID REFERENCES file_assets(id) ON DELETE RESTRICT,
 new_file_id UUID NOT NULL UNIQUE REFERENCES file_assets(id) ON DELETE RESTRICT,
 profile_version INTEGER NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_donor_image_history ON donor_image_history(donor_profile_id,id DESC);
CREATE TABLE public_media_deletions (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),file_asset_id UUID NOT NULL UNIQUE REFERENCES file_assets(id) ON DELETE RESTRICT,
 donor_profile_id UUID NOT NULL REFERENCES donor_profiles(id) ON DELETE RESTRICT,
 status VARCHAR(15) NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','DELETED')),
 attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count>=0),last_safe_error VARCHAR(30),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),deleted_at TIMESTAMPTZ,
 CHECK((status='DELETED')=(deleted_at IS NOT NULL))
);
CREATE FUNCTION donor_image_guard() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='UPDATE' AND OLD.image_file_id IS NOT NULL AND NEW.image_file_id IS NULL THEN
  RAISE EXCEPTION 'Controlled image replacement required' USING ERRCODE='23514'; END IF;
 IF NEW.image_file_id IS NOT NULL AND (TG_OP='INSERT' OR NEW.image_file_id IS DISTINCT FROM OLD.image_file_id) THEN
  PERFORM id FROM file_assets WHERE id=NEW.image_file_id FOR UPDATE;
  IF NOT EXISTS(SELECT 1 FROM file_assets f WHERE f.id=NEW.image_file_id AND f.asset_type='DONOR_IMAGE'
    AND f.storage_backend='cloudinary' AND f.verified_at IS NOT NULL
    AND f.cloudinary_public_id ~ '^yrc/donor-images/'
    AND NOT EXISTS(SELECT 1 FROM public_media_deletions WHERE file_asset_id=f.id)) THEN
   RAISE EXCEPTION 'Verified unretired donor image required' USING ERRCODE='23514'; END IF;
 END IF; RETURN NEW;
END $$;
CREATE TRIGGER donor_image_integrity BEFORE INSERT OR UPDATE ON donor_profiles
 FOR EACH ROW EXECUTE FUNCTION donor_image_guard();
CREATE FUNCTION guard_public_retirement() RETURNS TRIGGER LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='UPDATE' AND ((NEW.file_asset_id,NEW.donor_profile_id,NEW.created_at) IS DISTINCT FROM
  (OLD.file_asset_id,OLD.donor_profile_id,OLD.created_at) OR OLD.status='DELETED') THEN
  RAISE EXCEPTION 'Retirement identity immutable' USING ERRCODE='23514'; END IF;
 PERFORM id FROM file_assets WHERE id=NEW.file_asset_id FOR UPDATE;
 IF EXISTS(SELECT 1 FROM donor_profiles WHERE image_file_id=NEW.file_asset_id)
 OR NOT EXISTS(SELECT 1 FROM donor_image_history WHERE old_file_id=NEW.file_asset_id
               AND donor_profile_id=NEW.donor_profile_id) THEN
  RAISE EXCEPTION 'Committed image replacement required' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER public_retirement_guard BEFORE INSERT OR UPDATE ON public_media_deletions
 FOR EACH ROW EXECUTE FUNCTION guard_public_retirement();
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['requisition_documents','public_media_deletions'] LOOP
  EXECUTE format('CREATE TRIGGER no_delete BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['requisition_document_pages','donor_image_history'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation()',t);
  EXECUTE format('CREATE TRIGGER no_truncate BEFORE TRUNCATE ON %I FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation()',t);
 END LOOP;
END $$;

CREATE FUNCTION donor_image_history_required() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE previous UUID;
BEGIN
 IF TG_OP='UPDATE' THEN
  IF NEW.image_file_id IS NOT DISTINCT FROM OLD.image_file_id THEN RETURN NEW; END IF;
  previous=OLD.image_file_id;
 END IF;
 IF NEW.image_file_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM donor_image_history h
   JOIN file_assets f ON f.id=h.new_file_id WHERE h.donor_profile_id=NEW.id
   AND h.new_file_id=NEW.image_file_id AND h.old_file_id IS NOT DISTINCT FROM previous
   AND h.profile_version=NEW.version AND h.actor_user_id=f.uploaded_by_user_id) THEN
  RAISE EXCEPTION 'Donor image history required' USING ERRCODE='23514'; END IF; RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER donor_image_history_integrity AFTER INSERT OR UPDATE ON donor_profiles
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION donor_image_history_required();
