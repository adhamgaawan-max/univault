-- =============================================================================
-- UniVault - PostgreSQL 16: create the database, the two roles and grants
--
-- Run ONCE on the server, BEFORE the first Django migration, as the postgres
-- superuser, from an interactive terminal (it asks you to type two passwords):
--   sudo -u postgres psql -f /srv/univault/app/deploy/postgresql/01-create-db-and-roles.sql
-- (Not copied anywhere; it stays in the repository.)
-- Implements: SR-15 (least privilege: a schema-owner role used only for
--             migrations, and a restricted application role).
--
-- Roles:
--   univault_migrate  owns the database and the "public" schema; used ONLY to
--                     run "manage.py migrate".
--   univault_app      used by the running website. Can only SELECT, INSERT,
--                     UPDATE and DELETE rows (no CREATE/ALTER/DROP, no TRUNCATE).
--                     The audit table is restricted further to SELECT + INSERT
--                     by 02-post-migrate-grants.sql after migrations.
--
-- Passwords: none are stored in this file. The \password commands at the end
-- prompt for them and send only a SCRAM-SHA-256 hash to the server, so the
-- password never appears in shell history, process lists or server logs.
-- (If you really must script it, use instead:
--    ALTER ROLE univault_app PASSWORD 'CHANGE_ME_APP_PASSWORD';
--  but never commit a real password.)
-- Use the SAME univault_app password as DB_PASSWORD in /etc/univault/univault.env.
-- =============================================================================

\set ON_ERROR_STOP on

-- ---------------------------------------------------------------------------
-- 1. Roles (no superuser, cannot create databases/roles, cannot bypass RLS)
-- ---------------------------------------------------------------------------
CREATE ROLE univault_migrate WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE univault_app     WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

-- ---------------------------------------------------------------------------
-- 2. Database owned by the migration role
-- ---------------------------------------------------------------------------
CREATE DATABASE univault WITH OWNER univault_migrate ENCODING 'UTF8' TEMPLATE template0;

-- Nobody may connect or create temp tables unless granted explicitly.
REVOKE ALL ON DATABASE univault FROM PUBLIC;
GRANT CONNECT ON DATABASE univault TO univault_migrate, univault_app;

-- ---------------------------------------------------------------------------
-- 3. Schema privileges (inside the new database)
-- ---------------------------------------------------------------------------
\connect univault

-- In PostgreSQL 15+ the public schema belongs to "pg_database_owner" (here
-- univault_migrate) and PUBLIC has no CREATE right. We make the owner explicit
-- and also remove PUBLIC's USAGE, then grant only what the app needs.
ALTER SCHEMA public OWNER TO univault_migrate;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO univault_app;      -- use objects, but NOT create them

-- ---------------------------------------------------------------------------
-- 4. Default privileges: every table/sequence that univault_migrate creates
--    in the future (i.e. by Django migrations) automatically gets these grants.
-- ---------------------------------------------------------------------------
ALTER DEFAULT PRIVILEGES FOR ROLE univault_migrate IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO univault_app;

ALTER DEFAULT PRIVILEGES FOR ROLE univault_migrate IN SCHEMA public
    GRANT USAGE ON SEQUENCES TO univault_app;

-- ---------------------------------------------------------------------------
-- 5. Set the passwords (interactive prompts)
-- ---------------------------------------------------------------------------
\echo
\echo 'Enter a NEW password for univault_migrate (used only for migrations):'
\password univault_migrate
\echo 'Enter a NEW password for univault_app (must match DB_PASSWORD in /etc/univault/univault.env):'
\password univault_app

\echo
\echo 'Done. Check with:  \\du univault*   and   \\l univault'
