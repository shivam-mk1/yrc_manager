-- Existing metadata is deliberately NOT marked verified.
ALTER TABLE file_assets ADD COLUMN verified_at TIMESTAMPTZ;
ALTER TABLE file_assets ADD COLUMN storage_backend VARCHAR(10)
    CHECK (storage_backend IN ('local','s3'));
ALTER TABLE file_assets ADD CONSTRAINT verified_asset_metadata CHECK (
    verified_at IS NULL OR (storage_backend IS NOT NULL AND sha256 IS NOT NULL
        AND sha256 ~ '^[0-9a-f]{64}$')
);
CREATE UNIQUE INDEX uq_verified_requisition_digest
    ON file_assets(uploaded_by_user_id, sha256)
    WHERE asset_type = 'REQUISITION_SLIP' AND verified_at IS NOT NULL;
CREATE UNIQUE INDEX uq_request_requisition ON blood_requests(requisition_file_id);

ALTER TABLE ocr_extractions ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0);
ALTER TABLE ocr_extractions ADD COLUMN lease_token UUID;
ALTER TABLE ocr_extractions ADD COLUMN lease_until TIMESTAMPTZ;
CREATE INDEX idx_ocr_claim ON ocr_extractions(processing_status, lease_until, created_at);

CREATE FUNCTION enforce_request_requisition() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE asset file_assets%ROWTYPE;
BEGIN
    SELECT * INTO asset FROM file_assets WHERE id = NEW.requisition_file_id FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Requisition file does not exist' USING ERRCODE = '23503';
    END IF;
    IF asset.asset_type <> 'REQUISITION_SLIP' OR asset.verified_at IS NULL
        OR asset.uploaded_by_user_id <> NEW.created_by_user_id THEN
        RAISE EXCEPTION 'Verified owned requisition required' USING ERRCODE = '23514';
    END IF;
    IF NEW.ocr_extraction_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM ocr_extractions WHERE id = NEW.ocr_extraction_id
            AND file_asset_id = NEW.requisition_file_id
    ) THEN
        RAISE EXCEPTION 'OCR and requisition mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER request_requisition_integrity
    BEFORE INSERT OR UPDATE ON blood_requests
    FOR EACH ROW EXECUTE FUNCTION enforce_request_requisition();

CREATE FUNCTION protect_verified_asset() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.verified_at IS NOT NULL THEN
        RAISE EXCEPTION 'Verified asset metadata is immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER verified_asset_immutable BEFORE UPDATE ON file_assets
    FOR EACH ROW EXECUTE FUNCTION protect_verified_asset();

CREATE FUNCTION protect_ocr_file_reference() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.file_asset_id <> OLD.file_asset_id THEN
        RAISE EXCEPTION 'OCR file reference is immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ocr_file_immutable BEFORE UPDATE ON ocr_extractions
    FOR EACH ROW EXECUTE FUNCTION protect_ocr_file_reference();

ALTER TABLE blood_requests ADD CONSTRAINT request_required_text CHECK (
    BTRIM(patient_name) <> '' AND BTRIM(hospital_name) <> ''
);
