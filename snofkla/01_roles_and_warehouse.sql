-- =============================================================================
-- Run as ACCOUNTADMIN in Snowsight (Snowflake web UI) worksheet
-- Step 1 of 4: Roles, warehouse, database, schema
-- =============================================================================

-- ── Warehouse (compute) ──────────────────────────────────────────────────────
CREATE WAREHOUSE IF NOT EXISTS OPELLA_WH
  WAREHOUSE_SIZE = 'XSMALL'
  AUTO_SUSPEND = 60          -- suspend after 60s idle (cost control for dev/demo)
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE;

-- ── Database + Schema ─────────────────────────────────────────────────────────
CREATE DATABASE IF NOT EXISTS OPELLA_DW;
CREATE SCHEMA IF NOT EXISTS OPELLA_DW.PUBLIC;

-- ── Read-only application role (the app NEVER uses ACCOUNTADMIN) ────────────
CREATE ROLE IF NOT EXISTS OPELLA_READONLY_ROLE;

GRANT USAGE ON WAREHOUSE OPELLA_WH TO ROLE OPELLA_READONLY_ROLE;
GRANT USAGE ON DATABASE OPELLA_DW TO ROLE OPELLA_READONLY_ROLE;
GRANT USAGE ON SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_READONLY_ROLE;
GRANT SELECT ON ALL TABLES IN SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_READONLY_ROLE;
GRANT SELECT ON FUTURE TABLES IN SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_READONLY_ROLE;
GRANT SELECT ON ALL VIEWS IN SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_READONLY_ROLE;
GRANT SELECT ON FUTURE VIEWS IN SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_READONLY_ROLE;

-- ── A second role for dbt (needs CREATE privileges to build models) ─────────
-- Keep this SEPARATE from the app's runtime role — dbt builds tables,
-- the app only ever reads them. Never give the app this role.
CREATE ROLE IF NOT EXISTS OPELLA_DBT_ROLE;

GRANT USAGE ON WAREHOUSE OPELLA_WH TO ROLE OPELLA_DBT_ROLE;
GRANT USAGE ON DATABASE OPELLA_DW TO ROLE OPELLA_DBT_ROLE;
GRANT ALL ON SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_DBT_ROLE;
GRANT CREATE TABLE ON SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_DBT_ROLE;
GRANT CREATE VIEW ON SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_DBT_ROLE;

-- ── Service users ─────────────────────────────────────────────────────────────
-- App's runtime user — READ ONLY, used by apps/backend/.env
CREATE USER IF NOT EXISTS opella_svc
  PASSWORD = 'REPLACE_WITH_APP_USER_PASSWORD'
  DEFAULT_ROLE = OPELLA_READONLY_ROLE
  DEFAULT_WAREHOUSE = OPELLA_WH
  MUST_CHANGE_PASSWORD = FALSE;

GRANT ROLE OPELLA_READONLY_ROLE TO USER opella_svc;

-- dbt's build user — used by dbt/profiles.yml, separate credentials
CREATE USER IF NOT EXISTS opella_dbt
  PASSWORD = 'REPLACE_WITH_DBT_USER_PASSWORD'
  DEFAULT_ROLE = OPELLA_DBT_ROLE
  DEFAULT_WAREHOUSE = OPELLA_WH
  MUST_CHANGE_PASSWORD = FALSE;

GRANT ROLE OPELLA_DBT_ROLE TO USER opella_dbt;

-- ── Verify ────────────────────────────────────────────────────────────────────
SHOW WAREHOUSES LIKE 'OPELLA_WH';
SHOW DATABASES LIKE 'OPELLA_DW';
SHOW ROLES LIKE 'OPELLA%';
SHOW USERS LIKE 'opella%';
