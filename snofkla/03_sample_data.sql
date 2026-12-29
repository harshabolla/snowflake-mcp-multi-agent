-- =============================================================================
-- Step 3 of 4: Sample/demo data so you can test queries immediately
-- Run as OPELLA_DBT_ROLE in context: OPELLA_DW.PUBLIC
-- Uses fictional product names (not real brand data) — swap with real data
-- pipelines later via dbt staging models.
-- =============================================================================

USE DATABASE OPELLA_DW;
USE SCHEMA PUBLIC;

-- ── Dimensions ────────────────────────────────────────────────────────────────
INSERT INTO dim_product (product_id, product_name, brand, category, business_unit, is_active) VALUES
('P001', 'Product Alpha',   'CoreLine',  'Pain Relief',      'Consumer Health', TRUE),
('P002', 'Product Beta',    'CoreLine',  'Digestive Health',  'Consumer Health', TRUE),
('P003', 'Product Gamma',   'VitaBrand', 'Allergy',           'Consumer Health', TRUE),
('P004', 'Product Delta',   'VitaBrand', 'Digestive Health',  'Consumer Health', TRUE),
('P005', 'Product Epsilon', 'CoreLine',  'Respiratory',       'Consumer Health', TRUE);

INSERT INTO dim_region (region_id, country, region_name, continent) VALUES
('R001', 'India',         'South Asia',     'Asia'),
('R002', 'United States', 'North America',  'Americas'),
('R003', 'Germany',       'Western Europe', 'Europe'),
('R004', 'Brazil',        'South America',  'Americas'),
('R005', 'France',        'Western Europe', 'Europe');

INSERT INTO dim_channel (channel_id, channel_name) VALUES
('C001', 'Retail Pharmacy'),
('C002', 'E-commerce'),
('C003', 'Hospital'),
('C004', 'Distributor');

-- Generate a full year of dates for 2024 + partial 2025 via a recursive CTE
INSERT INTO dim_date (date_key, year, month, month_name, quarter, day_of_week)
SELECT
    d::DATE AS date_key,
    YEAR(d)  AS year,
    MONTH(d) AS month,
    MONTHNAME(d) AS month_name,
    QUARTER(d) AS quarter,
    DAYNAME(d) AS day_of_week
FROM (
    SELECT DATEADD(day, SEQ4(), '2024-01-01'::DATE) AS d
    FROM TABLE(GENERATOR(ROWCOUNT => 730))  -- 2024-01-01 through 2025-12-30
) 
WHERE d <= '2025-12-31';

-- ── Fact: Sales — randomized but deterministic synthetic data ───────────────
INSERT INTO fact_sales (sale_id, date_key, product_id, region_id, channel_id, gross_revenue, net_sales, units_sold, discount_amount)
SELECT
    UUID_STRING() AS sale_id,
    d.date_key,
    p.product_id,
    r.region_id,
    c.channel_id,
    ROUND(UNIFORM(5000, 50000, RANDOM()), 2) AS gross_revenue,
    0 AS net_sales,  -- computed below
    UNIFORM(100, 2000, RANDOM()) AS units_sold,
    ROUND(UNIFORM(200, 3000, RANDOM()), 2) AS discount_amount
FROM dim_date d
CROSS JOIN dim_product p
CROSS JOIN dim_region r
CROSS JOIN dim_channel c
WHERE MOD(ABS(HASH(d.date_key, p.product_id, r.region_id, c.channel_id)), 10) = 0  -- sparsify to a realistic volume
  AND d.date_key BETWEEN '2024-01-01' AND '2025-09-30';

UPDATE fact_sales SET net_sales = gross_revenue - discount_amount;

-- ── Fact: Inventory — one snapshot per product/region per month-start ──────
INSERT INTO fact_inventory (inventory_id, date_key, product_id, region_id, stock_on_hand, avg_daily_demand, days_of_supply, reorder_point, is_low_stock)
SELECT
    UUID_STRING() AS inventory_id,
    d.date_key,
    p.product_id,
    r.region_id,
    UNIFORM(500, 20000, RANDOM()) AS stock_on_hand,
    ROUND(UNIFORM(50, 500, RANDOM()), 2) AS avg_daily_demand,
    0 AS days_of_supply,  -- computed below
    1000 AS reorder_point,
    FALSE AS is_low_stock
FROM dim_date d
CROSS JOIN dim_product p
CROSS JOIN dim_region r
WHERE DAY(d.date_key) = 1   -- month-start snapshots only
  AND d.date_key BETWEEN '2024-01-01' AND '2025-09-01';

UPDATE fact_inventory
SET days_of_supply = ROUND(stock_on_hand / NULLIF(avg_daily_demand, 0), 1),
    is_low_stock = (stock_on_hand / NULLIF(avg_daily_demand, 0)) < 15;  -- flag <15 days of supply

-- ── Verify row counts ─────────────────────────────────────────────────────────
SELECT 'dim_product' AS tbl, COUNT(*) FROM dim_product
UNION ALL SELECT 'dim_region', COUNT(*) FROM dim_region
UNION ALL SELECT 'dim_channel', COUNT(*) FROM dim_channel
UNION ALL SELECT 'dim_date', COUNT(*) FROM dim_date
UNION ALL SELECT 'fact_sales', COUNT(*) FROM fact_sales
UNION ALL SELECT 'fact_inventory', COUNT(*) FROM fact_inventory;
