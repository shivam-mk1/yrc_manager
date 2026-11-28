-- Rationale and state matrix: docs/phase3b-design.md. Baselines are immutable.
INSERT INTO permissions(permission_key,description)
VALUES ('request.participate','Join and update own request participation');
INSERT INTO role_permissions(role_id,permission_key)
SELECT id,'request.participate' FROM roles WHERE name='Volunteer';

ALTER TABLE request_volunteers
    ADD COLUMN tag_active BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN current_tagged_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    ADD COLUMN tag_assigned_at TIMESTAMPTZ,
    ADD COLUMN tag_removed_at TIMESTAMPTZ,
    ADD COLUMN tag_removed_by_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    ADD COLUMN tag_version INTEGER NOT NULL DEFAULT 0 CHECK (tag_version >= 0),
    ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0);
-- Preserve original last-work timestamps while backfilling assignment metadata.
ALTER TABLE request_volunteers DISABLE TRIGGER update_timestamp;
UPDATE request_volunteers SET
    current_tagged_by_user_id=tagged_by_user_id,tag_assigned_at=created_at,tag_version=1,
    tag_active=participation_status NOT IN ('UNAVAILABLE','WITHDRAWN','DONE')
WHERE participation_source='TAGGED';
ALTER TABLE request_volunteers ENABLE TRIGGER update_timestamp;
-- Removal attribution of legacy rows is unknown: leave both removal columns NULL.
ALTER TABLE request_volunteers ADD CONSTRAINT ck_tag_lifecycle CHECK (
    (tag_version=0 AND NOT tag_active AND current_tagged_by_user_id IS NULL
        AND tag_assigned_at IS NULL AND tag_removed_at IS NULL AND tag_removed_by_user_id IS NULL)
    OR (tag_version>0 AND current_tagged_by_user_id IS NOT NULL AND tag_assigned_at IS NOT NULL
        AND ((tag_active AND tag_removed_at IS NULL AND tag_removed_by_user_id IS NULL)
            OR (NOT tag_active AND ((tag_removed_at IS NULL AND tag_removed_by_user_id IS NULL)
                OR (tag_removed_at IS NOT NULL AND tag_removed_by_user_id IS NOT NULL)))))
);
ALTER TABLE request_volunteers ADD CONSTRAINT uq_participant_request UNIQUE(id,request_id);
CREATE INDEX idx_active_request_tags ON request_volunteers(request_id,created_at,id)
    WHERE tag_active;
CREATE INDEX idx_participant_user_request ON request_volunteers(volunteer_user_id,request_id);

CREATE TABLE request_activity (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id UUID NOT NULL REFERENCES blood_requests(id) ON DELETE RESTRICT,
    actor_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    participant_id UUID NOT NULL,
    event_type VARCHAR(30) NOT NULL CHECK (event_type IN (
        'LEGACY_SNAPSHOT','TAGGED','TAG_REMOVED','JOINED','ACKNOWLEDGED','DECLINED',
        'WORK_STARTED','DONOR_FOUND','WITHDRAWN')),
    old_status VARCHAR(20) CHECK (old_status IN ('NOTIFIED','ACKNOWLEDGED','WORKING',
        'DONOR_FOUND','UNAVAILABLE','DONE','WITHDRAWN')),
    new_status VARCHAR(20) NOT NULL CHECK (new_status IN ('NOTIFIED','ACKNOWLEDGED','WORKING',
        'DONOR_FOUND','UNAVAILABLE','DONE','WITHDRAWN')),
    tag_version INTEGER NOT NULL CHECK (tag_version >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY(participant_id,request_id) REFERENCES request_volunteers(id,request_id)
        ON DELETE RESTRICT,
    CHECK ((event_type='LEGACY_SNAPSHOT' AND actor_user_id IS NULL)
        OR (event_type<>'LEGACY_SNAPSHOT' AND actor_user_id IS NOT NULL))
);
INSERT INTO request_activity(request_id,participant_id,event_type,new_status,tag_version)
SELECT request_id,id,'LEGACY_SNAPSHOT',participation_status,tag_version FROM request_volunteers;
CREATE INDEX idx_request_activity_timeline ON request_activity(request_id,id DESC);
CREATE TRIGGER activity_immutable BEFORE UPDATE OR DELETE ON request_activity
    FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();
CREATE TRIGGER activity_no_truncate BEFORE TRUNCATE ON request_activity
    FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation();
CREATE TRIGGER participant_no_delete BEFORE DELETE ON request_volunteers
    FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();
CREATE TRIGGER participant_no_truncate BEFORE TRUNCATE ON request_volunteers
    FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_mutation();

CREATE FUNCTION enforce_coordination() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE domain UUID; state TEXT;
BEGIN
    SELECT domain_id,status INTO domain,state FROM blood_requests WHERE id=NEW.request_id
        FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Missing request' USING ERRCODE='23503'; END IF;
    IF state NOT IN ('OPEN','IN_PROGRESS','PARTIALLY_FULFILLED') THEN
        RAISE EXCEPTION 'Request is closed for coordination' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM domains WHERE id=domain AND is_active) THEN
        RAISE EXCEPTION 'Inactive domain' USING ERRCODE='23514';
    END IF;
    IF TG_OP='UPDATE' THEN
        IF (NEW.request_id,NEW.volunteer_user_id,NEW.participation_source,NEW.tagged_by_user_id)
            IS DISTINCT FROM
            (OLD.request_id,OLD.volunteer_user_id,OLD.participation_source,OLD.tagged_by_user_id) THEN
            RAISE EXCEPTION 'Participation origin is immutable' USING ERRCODE='23514';
        END IF;
        NEW.version=OLD.version+1;
        IF NEW.tag_active AND NOT OLD.tag_active THEN
            IF NEW.tag_version<>OLD.tag_version+1 OR OLD.participation_status='DONE' THEN
                RAISE EXCEPTION 'Invalid new tag generation' USING ERRCODE='23514';
            END IF;
        ELSIF NEW.tag_version<>OLD.tag_version
            OR (NEW.current_tagged_by_user_id,NEW.tag_assigned_at) IS DISTINCT FROM
                (OLD.current_tagged_by_user_id,OLD.tag_assigned_at) THEN
            RAISE EXCEPTION 'Invalid tag attribution change' USING ERRCODE='23514';
        END IF;
        IF OLD.tag_active AND NOT NEW.tag_active
            AND (NEW.tag_removed_at IS NULL OR NEW.tag_removed_by_user_id IS NULL) THEN
            RAISE EXCEPTION 'Tag removal attribution required' USING ERRCODE='23514';
        END IF;
        IF OLD.tag_active=NEW.tag_active AND NEW.tag_version=OLD.tag_version
            AND (NEW.tag_removed_at,NEW.tag_removed_by_user_id) IS DISTINCT FROM
                (OLD.tag_removed_at,OLD.tag_removed_by_user_id) THEN
            RAISE EXCEPTION 'Tag removal attribution is immutable' USING ERRCODE='23514';
        END IF;
        IF NEW.participation_status<>OLD.participation_status AND NOT (
            (OLD.participation_status='NOTIFIED' AND OLD.tag_active
                AND NEW.participation_status IN ('ACKNOWLEDGED','UNAVAILABLE'))
            OR (OLD.participation_status='ACKNOWLEDGED'
                AND NEW.participation_status IN ('WORKING','UNAVAILABLE','WITHDRAWN'))
            OR (OLD.participation_status='WORKING'
                AND NEW.participation_status IN ('DONOR_FOUND','WITHDRAWN'))
            OR (OLD.participation_status='DONOR_FOUND'
                AND NEW.participation_status IN ('WORKING','WITHDRAWN'))
            OR (OLD.participation_status IN ('NOTIFIED','UNAVAILABLE','WITHDRAWN')
                AND NOT OLD.tag_active AND NEW.participation_status='WORKING')
            OR (OLD.participation_status IN ('UNAVAILABLE','WITHDRAWN')
                AND NOT OLD.tag_active AND NEW.tag_active AND NEW.participation_status='NOTIFIED')
        ) THEN RAISE EXCEPTION 'Invalid participation transition' USING ERRCODE='23514'; END IF;
    ELSE
        IF NEW.version<>1 OR NOT (
            (NEW.participation_source='SELF_JOINED' AND NEW.participation_status='WORKING'
                AND NOT NEW.tag_active AND NEW.tag_version=0)
            OR (NEW.participation_source='TAGGED' AND NEW.participation_status='NOTIFIED'
                AND NEW.tag_active AND NEW.tag_version=1
                AND NEW.current_tagged_by_user_id=NEW.tagged_by_user_id)
        ) THEN RAISE EXCEPTION 'Invalid initial participation' USING ERRCODE='23514'; END IF;
    END IF;
    IF NEW.tag_active AND NEW.participation_status IN ('UNAVAILABLE','WITHDRAWN','DONE') THEN
        RAISE EXCEPTION 'Inactive participation cannot hold a current tag' USING ERRCODE='23514';
    END IF;
    IF TG_OP='INSERT' OR (NEW.tag_active AND NOT OLD.tag_active)
        OR (NEW.participation_status<>OLD.participation_status
            AND NEW.participation_status IN ('ACKNOWLEDGED','WORKING','DONOR_FOUND')) THEN
        IF NOT EXISTS (SELECT 1 FROM users u JOIN roles r ON r.id=u.role_id
            JOIN user_domains ud ON ud.user_id=u.id
            WHERE u.id=NEW.volunteer_user_id AND u.is_active AND r.name='Volunteer'
                AND ud.domain_id=domain) THEN
            RAISE EXCEPTION 'Active domain Volunteer required' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER coordination_integrity BEFORE INSERT OR UPDATE ON request_volunteers
    FOR EACH ROW EXECUTE FUNCTION enforce_coordination();

ALTER TABLE notifications ADD COLUMN request_activity_id BIGINT UNIQUE
    REFERENCES request_activity(id) ON DELETE RESTRICT;
CREATE INDEX idx_notification_recipient_page ON notifications(recipient_user_id,created_at DESC,id);
CREATE FUNCTION enforce_tag_notification() RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE event request_activity%ROWTYPE; recipient UUID;
BEGIN
    IF NEW.request_activity_id IS NULL THEN RETURN NEW; END IF;
    SELECT * INTO event FROM request_activity WHERE id=NEW.request_activity_id;
    SELECT volunteer_user_id INTO recipient FROM request_volunteers WHERE id=event.participant_id;
    IF event.event_type NOT IN ('TAGGED','TAG_REMOVED')
        OR NEW.recipient_user_id IS DISTINCT FROM recipient
        OR NEW.reference_id IS DISTINCT FROM event.request_id
        OR NEW.reference_type IS DISTINCT FROM 'BLOOD_REQUEST'
        OR NEW.notification_type IS DISTINCT FROM ('REQUEST_' || event.event_type)
        OR NEW.push_status IS DISTINCT FROM 'NOT_REQUIRED'
        OR NEW.title IS DISTINCT FROM 'Blood request assignment'
        OR NEW.body IS DISTINCT FROM (CASE WHEN event.event_type='TAGGED'
            THEN 'You have been tagged on a blood request.'
            ELSE 'Your tag on a blood request has been removed.' END) THEN
        RAISE EXCEPTION 'Invalid coordination notification' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER tag_notification_integrity BEFORE INSERT OR UPDATE ON notifications
    FOR EACH ROW EXECUTE FUNCTION enforce_tag_notification();
