-- 0014 has already been applied;correct original JPEG support forward-only.
-- Preserve every existing PNG asset/document/history row.
DO $$ DECLARE existing TEXT;BEGIN
 SELECT conname INTO STRICT existing FROM pg_constraint
 WHERE conrelid='file_assets'::regclass AND contype='c'
 AND pg_get_constraintdef(oid) LIKE '%cloudinary_public_id%'
 AND pg_get_constraintdef(oid) LIKE '%mime_type%';
 EXECUTE format('ALTER TABLE file_assets DROP CONSTRAINT %I',existing);
END $$;
ALTER TABLE file_assets ADD CONSTRAINT verified_public_image_metadata CHECK(
 (storage_backend='cloudinary' AND asset_type IN ('REQUISITION_SLIP','DONOR_IMAGE')
  AND cloudinary_public_id IS NOT NULL AND cloudinary_public_id ~ '^yrc/(donor-images|requisition-pages)/[0-9a-f]{64}$'
  AND secure_url IS NOT NULL AND secure_url ~ '^https://res[.]cloudinary[.]com/[A-Za-z0-9_-]+/image/upload/v[0-9]+/yrc/(donor-images|requisition-pages)/[0-9a-f]{64}[.](png|jpg|jpeg)$'
  AND secure_url ~ ('/' || cloudinary_public_id || '[.](png|jpg|jpeg)$')
  AND ((asset_type='REQUISITION_SLIP' AND cloudinary_public_id ~ '^yrc/requisition-pages/')
   OR (asset_type='DONOR_IMAGE' AND cloudinary_public_id ~ '^yrc/donor-images/'))
  AND ((mime_type='image/png' AND secure_url LIKE '%.png') OR
       (mime_type='image/jpeg' AND (secure_url LIKE '%.jpg' OR secure_url LIKE '%.jpeg')))
  AND verified_at IS NOT NULL AND image_width IS NOT NULL AND image_height IS NOT NULL
  AND image_width>0 AND image_height>0 AND image_width::bigint*image_height<=16000000)
 OR (storage_backend IS DISTINCT FROM 'cloudinary' AND cloudinary_public_id IS NULL
     AND secure_url IS NULL AND image_width IS NULL AND image_height IS NULL));
