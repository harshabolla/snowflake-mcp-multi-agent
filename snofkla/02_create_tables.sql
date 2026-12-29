-- =============================================================================
-- Run as OPELLA_DBT_ROLE (or ACCOUNTADMIN) in context: OPELLA_DW.PUBLIC
-- Step 2 of 4: Star schema tables matching your semantic layer
-- =============================================================================
-- IMPORTANT: Column names below are inferred from your semantic layer's
-- documented metrics (net_sales, gross_revenue, stock_on_hand, days_of_supply)
-- and dimensions (product, country, channel, month). Before running this in
-- production, cross-check against your actual
-- apps/backend/app/semantic/semantic_layer.py (or its YAML config) and adjust
-- column names if they differ — the SQL generator/validator must match
-- EXACTLY what's declared there, or SQLValidator will reject valid queries.

USE DATABASE OPELLA_DW;
USE SCHEMA PUBLIC;
USE WAREHOUSE OPELLA_WH;

-- ── Dimension: Product ───────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_product (
    product_id      VARCHAR(20)   PRIMARY KEY,
    product_name    VARCHAR(100)  NOT NULL,
    brand           VARCHAR(100),
    category        VARCHAR(50),
    business_unit   VARCHAR(50),
    is_active       BOOLEAN       DEFAULT TRUE
);

-- ── Dimension: Region/Geography ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_region (
    region_id       VARCHAR(20)   PRIMARY KEY,
    country         VARCHAR(100)  NOT NULL,
    region_name     VARCHAR(100),
    continent       VARCHAR(50)
);

-- ── Dimension: Channel ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_channel (
    channel_id      VARCHAR(20)   PRIMARY KEY,
    channel_name    VARCHAR(100)  NOT NULL   -- e.g. Retail, E-commerce, Hospital, Distributor
);

-- ── Dimension: Date ───────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS dim_date (
    date_key        DATE          PRIMARY KEY,
    year            INT           NOT NULL,
    month           INT           NOT NULL,
    month_name      VARCHAR(20)   NOT NULL,
    quarter         INT           NOT NULL,
    day_of_week     VARCHAR(20)
);

-- ── Fact: Sales (grain = one row per product/region/channel/day) ───────────
CREATE TABLE IF NOT EXISTS fact_sales (
    sale_id         VARCHAR(36)   PRIMARY KEY,
    date_key        DATE          NOT NULL REFERENCES dim_date(date_key),
    product_id      VARCHAR(20)   NOT NULL REFERENCES dim_product(product_id),
    region_id       VARCHAR(20)   NOT NULL REFERENCES dim_region(region_id),
    channel_id      VARCHAR(20)   NOT NULL REFERENCES dim_channel(channel_id),
    gross_revenue   NUMBER(18,2)  NOT NULL,   -- revenue before deductions
    net_sales       NUMBER(18,2)  NOT NULL,   -- revenue after discounts/returns/rebates
    units_sold      INT           NOT NULL,
    discount_amount NUMBER(18,2) DEFAULT 0
);

-- ── Fact: Inventory (grain = one row per product/region/day snapshot) ──────
CREATE TABLE IF NOT EXISTS fact_inventory (
    inventory_id      VARCHAR(36)  PRIMARY KEY,
    date_key          DATE         NOT NULL REFERENCES dim_date(date_key),
    product_id        VARCHAR(20)  NOT NULL REFERENCES dim_product(product_id),
    region_id         VARCHAR(20)  NOT NULL REFERENCES dim_region(region_id),
    stock_on_hand     INT          NOT NULL,   -- units currently in stock
    avg_daily_demand  NUMBER(10,2),            -- used to compute days_of_supply
    days_of_supply    NUMBER(10,2),            -- stock_on_hand / avg_daily_demand
    reorder_point     INT,
    is_low_stock      BOOLEAN      DEFAULT FALSE
);

-- ── Verify structure ──────────────────────────────────────────────────────────
SHOW TABLES IN SCHEMA OPELLA_DW.PUBLIC;
DESCRIBE TABLE fact_sales;
DESCRIBE TABLE fact_inventory;
