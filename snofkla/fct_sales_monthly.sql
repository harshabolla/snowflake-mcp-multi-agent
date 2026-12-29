-- Target path: dbt/models/marts/fct_sales_monthly.sql
-- Final mart: this is the table the app's semantic layer / SQL generator
-- should actually query for monthly rollups (matches "net_sales" /
-- "gross_revenue" metric definitions in your semantic layer).

with enriched as (
    select * from {{ ref('int_sales_enriched') }}
)

select
    year,
    month,
    month_name,
    quarter,
    product_id,
    product_name,
    brand,
    category,
    business_unit,
    country,
    channel_name,
    sum(gross_revenue) as gross_revenue,
    sum(net_sales) as net_sales,
    sum(units_sold) as units_sold,
    sum(discount_amount) as discount_amount,
    round(avg(discount_pct), 2) as avg_discount_pct
from enriched
group by
    year, month, month_name, quarter,
    product_id, product_name, brand, category, business_unit,
    country, channel_name
