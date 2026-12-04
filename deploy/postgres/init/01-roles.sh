#!/usr/bin/env bash
# Creates the three Synitree database roles and hands the database to the owner role.
# Runs as the superuser: automatically through the postgres image's init hook, or by hand in CI.
set -euo pipefail

: "${POSTGRES_USER:?}" "${POSTGRES_DB:?}"
owner_pw="${SYNITREE_OWNER_PASSWORD:-owner_dev_password}"
app_pw="${SYNITREE_APP_PASSWORD:-app_dev_password}"
system_pw="${SYNITREE_SYSTEM_PASSWORD:-system_dev_password}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v owner_pw="$owner_pw" -v app_pw="$app_pw" -v system_pw="$system_pw" -v db="$POSTGRES_DB" <<'SQL'
CREATE ROLE synitree_owner LOGIN PASSWORD :'owner_pw';
CREATE ROLE synitree_app LOGIN NOBYPASSRLS PASSWORD :'app_pw';
-- BYPASSRLS is safe only because table grants limit this role to a few cross-tenant tables.
CREATE ROLE synitree_system LOGIN BYPASSRLS PASSWORD :'system_pw';

ALTER ROLE synitree_app SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE synitree_system SET idle_in_transaction_session_timeout = '30s';

ALTER DATABASE :"db" OWNER TO synitree_owner;
ALTER SCHEMA public OWNER TO synitree_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO synitree_app, synitree_system;
SQL
