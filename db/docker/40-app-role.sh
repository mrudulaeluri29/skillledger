#!/bin/sh
# Runs once, on first start of the Postgres container, after schema, indexes
# and seed. Creates the least-privilege role the app connects as: it can read
# and write rows but cannot TRUNCATE, ALTER, or disable triggers, so the
# ledger guards cannot be bypassed from the application.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v app_user="$APP_DB_USER" -v app_password="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password';
GRANT CONNECT ON DATABASE :"DBNAME" TO :"app_user";
GRANT USAGE ON SCHEMA skillledger TO :"app_user";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA skillledger TO :"app_user";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA skillledger TO :"app_user";
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA skillledger TO :"app_user";
-- The ledger is append-only for the app at the privilege level too.
REVOKE UPDATE, DELETE, TRUNCATE ON skillledger.verification_ledger FROM :"app_user";
ALTER ROLE :"app_user" SET search_path = skillledger;
SQL
