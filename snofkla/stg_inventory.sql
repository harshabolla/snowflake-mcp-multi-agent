-- Target path: dbt/models/staging/stg_inventory.sql

with source as (
    select * from {{ source('raw', 'fact_inventory') }}
)

select
    inventory_id,
    date_key,
    product_id,
    region_id,
    stock_on_hand,
    avg_daily_demand,
    days_of_supply,
    reorder_point,
    is_low_stock
from source
