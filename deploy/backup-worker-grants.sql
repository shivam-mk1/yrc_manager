-- OPERATOR TEMPLATE ONLY;not an application migration and never executed by CI.
-- Supply existing role/schema identifiers via psql variables,not API input.
-- Run in the metadata database as its authorized owner after migrations.
-- Do not grant this role ownership,superuser,CREATEROLE,or source write access.
GRANT USAGE ON SCHEMA :"schema" TO :"worker_role";
GRANT SELECT ON
 :"schema".users,:"schema".roles,:"schema".role_permissions,
 :"schema".user_domains,:"schema".domains,:"schema".alembic_version,
 :"schema".backup_runs,:"schema".restore_logs,:"schema".backup_schedules,
 :"schema".backup_worker_health
 TO :"worker_role";
GRANT SELECT,INSERT,UPDATE ON :"schema".backup_runs,:"schema".backup_schedules,
 :"schema".backup_worker_health TO :"worker_role";
-- Executor cannot create restore requests or alter identity/approval/reason/source.
GRANT UPDATE(status,pre_backup_run_id,started_at,completed_at,lease_owner,lease_token,
 lease_expires_at,source_revision,validated_revision,staging_checks,
 staging_verified_at,safe_error_code) ON :"schema".restore_logs TO :"worker_role";
GRANT INSERT ON :"schema".backup_activity,:"schema".restore_activity,
 :"schema".audit_logs TO :"worker_role";
GRANT USAGE ON SEQUENCE :"schema".backup_activity_id_seq,
 :"schema".restore_activity_id_seq,:"schema".audit_logs_id_seq TO :"worker_role";
-- Source database:use a DIFFERENT read-only login and independent connection URL.
-- Run the following separately in the source database with source_role configured:
-- GRANT CONNECT ON DATABASE :"source_database" TO :"source_role";
-- GRANT USAGE ON SCHEMA :"schema" TO :"source_role";
-- GRANT SELECT ON ALL TABLES IN SCHEMA :"schema" TO :"source_role";
-- GRANT SELECT ON ALL SEQUENCES IN SCHEMA :"schema" TO :"source_role";
-- Reapply SELECT grants for new migrated tables using a reviewed owner default policy.
-- Staging credentials:separate login owning ONLY the fixed isolated staging DB.
-- They must have no CONNECT/write rights on production. Never use the source login.
