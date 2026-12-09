#!/usr/bin/env bash
set -euo pipefail

# Initialize PostgreSQL roles, extensions, and least-privilege defaults for emr_intelligence.
# Runs only on first initialization of an empty PostgreSQL data directory.

: "${POSTGRES_USER:?POSTGRES_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${EMR_APP_USER:?EMR_APP_USER is required}"
: "${EMR_APP_PASSWORD:?EMR_APP_PASSWORD is required}"

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  -v app_user="$EMR_APP_USER" \
  -v app_password="$EMR_APP_PASSWORD" \
  -v admin_user="$POSTGRES_USER" \
  -v target_db="$POSTGRES_DB" <<'EOSQL'
SELECT set_config('emr.app_user', :'app_user', false);
SELECT set_config('emr.app_password', :'app_password', false);
SELECT set_config('emr.admin_user', :'admin_user', false);
SELECT set_config('emr.target_db', :'target_db', false);

-- Ensure UTC timezone at the database level per docs/03_DATABASE_DESIGN.md
DO $$
DECLARE
  v_db text := current_setting('emr.target_db');
BEGIN
  EXECUTE format('ALTER DATABASE %I SET timezone TO ''UTC''', v_db);
END
$$;

-- UUID generation & cryptographic helpers (PostgreSQL 17 also includes gen_random_uuid())
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Create or update the non-superuser application runtime role
DO $$
DECLARE
  v_app_user text := current_setting('emr.app_user');
  v_app_password text := current_setting('emr.app_password');
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_app_user) THEN
    EXECUTE format(
      'CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
      v_app_user,
      v_app_password
    );
  ELSE
    EXECUTE format(
      'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
      v_app_user,
      v_app_password
    );
  END IF;
END
$$;

-- Least-privilege grants on the database and public schema
DO $$
DECLARE
  v_app_user text := current_setting('emr.app_user');
  v_admin_user text := current_setting('emr.admin_user');
  v_db text := current_setting('emr.target_db');
BEGIN
  REVOKE CREATE ON SCHEMA public FROM PUBLIC;
  EXECUTE format('REVOKE CREATE ON SCHEMA public FROM %I', v_app_user);

  EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', v_db, v_app_user);
  EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', v_app_user);

  -- Existing objects (if any)
  EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO %I', v_app_user);
  EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %I', v_app_user);

  -- Future tables/sequences created by emr_admin (e.g., via Alembic migrations)
  EXECUTE format(
    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I',
    v_admin_user,
    v_app_user
  );
  EXECUTE format(
    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO %I',
    v_admin_user,
    v_app_user
  );
END
$$;
EOSQL
