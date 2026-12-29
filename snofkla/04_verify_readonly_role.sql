-- =============================================================================
-- Step 4 of 4: Verify the read-only role actually works AND actually can't write
-- Run these as the opella_svc user (not ACCOUNTADMIN) to simulate what the app will do
-- =============================================================================

-- Switch to the app's actual runtime identity for this test:
USE ROLE OPELLA_READONLY_ROLE;
USE WAREHOUSE OPELLA_WH;
USE DATABASE OPELLA_DW;
USE SCHEMA PUBLIC;

-- This MUST succeed:
SELECT COUNT(*) AS total_sales_rows FROM fact_sales;

-- This MUST succeed:
SELECT
    p.product_name,
    r.country,
    SUM(f.net_sales) AS total_net_sales
FROM fact_sales f
JOIN dim_product p ON f.product_id = p.product_id
JOIN dim_region r ON f.region_id = r.region_id
WHERE r.country = 'India'
GROUP BY p.product_name, r.country
ORDER BY total_net_sales DESC;

-- This MUST FAIL with an authorization error (proves read-only is enforced
-- at the Snowflake level, not just in application code):
-- DELETE FROM fact_sales WHERE 1=1;

-- This MUST ALSO FAIL:
-- CREATE TABLE test_table (x INT);

-- If both commented-out statements above fail with "SQL access control error"
-- when uncommented and run, your read-only role is correctly locked down.
