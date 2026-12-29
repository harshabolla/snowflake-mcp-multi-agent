-- Target path: dbt/models/staging/stg_sales.sql
-- Staging: light cleaning/renaming only, no business logic.

with source as (
    select * from {{ source('raw', 'fact_sales') }}
)

select
    sale_id,
    date_key,
    product_id,
    region_id,
    channel_id,
    gross_revenue,
    net_sales,
    units_sold,
    discount_amount
from source
where net_sales is not null
