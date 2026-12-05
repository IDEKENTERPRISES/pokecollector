#!/bin/sh
# Give the app its own database role that is NOT a superuser (optional, recommended).
# Run it inside the PostgreSQL container; it is safe to run again.
#
#   docker exec -i -e APP_DB_PASSWORD='<new password>' <postgres container> sh < scripts/setup-db-app-role.sh
#
# Then set POSTGRES_APP_USER / POSTGRES_APP_PASSWORD for the stack and redeploy.
# Full steps, checks and rollback: docs/DEPLOYMENT.md, "A database role that is not a superuser".
#
# What it does, in one transaction:
#   * creates the role (default pokemon_app): login only, no superuser/createdb/createrole;
#   * lets it use and create in the database and the public schema;
#   * makes it the owner of the app's tables, sequences and types, so startup migrations,
#     backups and restores keep working;
#   * re-creates the unaccent extension under it (a restore drops and re-creates it).
# It deletes no data. The superuser keeps full access, so rolling back is only a settings change.
set -eu

APP_DB_USER="${APP_DB_USER:-pokemon_app}"
SUPERUSER="${POSTGRES_USER:-pokemon}"
DATABASE="${POSTGRES_DB:-pokemon_tcg}"

if [ -z "${APP_DB_PASSWORD:-}" ]; then
  echo >&2 "ERROR: set APP_DB_PASSWORD to the new role's password."
  exit 1
fi
case "$APP_DB_PASSWORD" in
  *[!A-Za-z0-9._~-]*)
    echo >&2 "ERROR: the password goes into a connection URL; use only letters, digits and . _ ~ -"
    exit 1
    ;;
esac
if [ "$APP_DB_PASSWORD" = "${POSTGRES_PASSWORD:-}" ]; then
  echo >&2 "ERROR: use a password different from POSTGRES_PASSWORD, or the app could still sign in as the superuser."
  exit 1
fi
if [ "$APP_DB_USER" = "$SUPERUSER" ]; then
  echo >&2 "ERROR: APP_DB_USER must not be the superuser ($SUPERUSER)."
  exit 1
fi
export APP_DB_USER APP_DB_PASSWORD

psql --no-psqlrc --quiet --single-transaction -v ON_ERROR_STOP=1 -U "$SUPERUSER" -d "$DATABASE" <<'SQL'
\getenv app_user APP_DB_USER
\getenv app_password APP_DB_PASSWORD

SELECT format('CREATE ROLE %I', :'app_user')
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'app_user') \gexec
ALTER ROLE :"app_user" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'app_password';

-- No inherited powers (pg_read_server_files and the like).
SELECT format('REVOKE %I FROM %I', granted.rolname, :'app_user')
  FROM pg_auth_members m
  JOIN pg_roles granted ON granted.oid = m.roleid
  JOIN pg_roles member ON member.oid = m.member
 WHERE member.rolname = :'app_user' \gexec

-- CREATE on the database lets it (re-)create the trusted extensions the app uses.
GRANT CONNECT, TEMPORARY, CREATE ON DATABASE :"DBNAME" TO :"app_user";
GRANT USAGE, CREATE ON SCHEMA public TO :"app_user";

-- Tables first: sequences belonging to a column follow their table.
SELECT format('ALTER TABLE public.%I OWNER TO %I', c.relname, :'app_user')
  FROM pg_class c
 WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')
   AND NOT EXISTS (SELECT FROM pg_depend d
                    WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e') \gexec
SELECT format('ALTER SEQUENCE public.%I OWNER TO %I', c.relname, :'app_user')
  FROM pg_class c
 WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'S'
   AND NOT EXISTS (SELECT FROM pg_depend d
                    WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype IN ('a', 'i', 'e')) \gexec
SELECT format('ALTER VIEW public.%I OWNER TO %I', c.relname, :'app_user')
  FROM pg_class c
 WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'v'
   AND NOT EXISTS (SELECT FROM pg_depend d
                    WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e') \gexec
SELECT format('ALTER TYPE public.%I OWNER TO %I', t.typname, :'app_user')
  FROM pg_type t
 WHERE t.typnamespace = 'public'::regnamespace AND t.typtype = 'e'
   AND NOT EXISTS (SELECT FROM pg_depend d
                    WHERE d.classid = 'pg_type'::regclass AND d.objid = t.oid AND d.deptype = 'e') \gexec

-- An extension's owner cannot be changed, so drop and re-create it as the app role.
-- Without CASCADE: if anything depended on it, this stops and nothing changes.
SELECT EXISTS (SELECT FROM pg_extension WHERE extname = 'pg_trgm') AS had_trgm \gset
SELECT format('DROP EXTENSION %I', e.extname)
  FROM pg_extension e JOIN pg_roles r ON r.oid = e.extowner
 WHERE e.extname IN ('unaccent', 'pg_trgm') AND r.rolname <> :'app_user' \gexec
SET ROLE :"app_user";
CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public;
\if :had_trgm
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;
\endif
RESET ROLE;
SQL

echo "Role '$APP_DB_USER' is ready. Set POSTGRES_APP_USER and POSTGRES_APP_PASSWORD for the stack, then redeploy."
