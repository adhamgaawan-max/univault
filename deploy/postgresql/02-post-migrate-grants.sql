-- =============================================================================
-- UniVault - PostgreSQL 16: grants to apply AFTER Django migrations
--
-- Run as the postgres superuser AFTER every "manage.py migrate":
--   sudo -u postgres psql -f /srv/univault/app/deploy/postgresql/02-post-migrate-grants.sql
-- (Not copied anywhere; it stays in the repository. Safe to run many times.)
-- Implements: SR-15 (least privilege) and the audit-log integrity requirement:
--             the web application can ADD audit events and READ them, but can
--             never change or remove them (no UPDATE, DELETE or TRUNCATE).
--
-- Notes for the Django code (the audit table is append-only for univault_app):
--   * Create audit rows with AuditEvent.objects.create(...) or
--     save(force_insert=True). A plain save() on an object that already has a
--     primary key first tries an UPDATE, which will now fail.
--   * Foreign keys TO audit_auditevent rows must not use on_delete=CASCADE or
--     SET_NULL from other tables (both need DELETE/UPDATE on this table).
-- =============================================================================

\set ON_ERROR_STOP on
\connect univault

-- 1. Safety net: make sure every existing table and sequence has the normal
--    application grants (the default privileges should already have done this).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO univault_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO univault_app;

-- 2. Make the audit log append-only for the application role.
--    (Fails with "relation does not exist" if migrations have not been run.)
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON TABLE public.audit_auditevent FROM univault_app;
GRANT SELECT, INSERT ON TABLE public.audit_auditevent TO univault_app;

-- 3. Show the result. For audit_auditevent the univault_app entry must read
--    "univault_app=ar/univault_migrate"  (a = INSERT, r = SELECT only).
\dp public.audit_auditevent

-- 4. Prove it: as univault_app, an UPDATE must be refused.
--    Expected output: ERROR:  permission denied for table audit_auditevent
\set ON_ERROR_STOP off
SET ROLE univault_app;
UPDATE public.audit_auditevent SET id = id WHERE false;
DELETE FROM public.audit_auditevent WHERE false;
RESET ROLE;
\echo 'If you saw two "permission denied for table audit_auditevent" errors above, the audit log is protected.'
