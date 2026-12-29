-- Target path: dbt/models/marts/int_sales_enriched.sql
-- Intermediate: join facts to dimensions, add business logic (margin %, flags)

with sales as (
    select * from {{ ref('stg_sales') }}
),

products as (
    select * from {{ source('raw', 'dim_product') }}
),

regions as (
    select * from {{ source('raw', 'dim_region') }}
),

channels as (
    select * from {{ source('raw', 'dim_channel') }}
),

dates as (
    select * from {{ source('raw', 'dim_date') }}
)

select
    s.sale_id,
    d.date_key,
    d.year,
    d.month,
    d.month_name,
    d.quarter,
    p.product_id,
    p.product_name,
    p.brand,
    p.category,
    p.business_unit,
    r.region_id,
    r.country,
    r.continent,
    c.channel_id,
    c.channel_name,
    s.gross_revenue,
    s.net_sales,
    s.units_sold,
    s.discount_amount,
    round(s.discount_amount / nullif(s.gross_revenue, 0) * 100, 2) as discount_pct
from sales s
join products p on s.product_id = p.product_id
join regions r on s.region_id = r.region_id
join channels c on s.channel_id = c.channel_id
join dates d on s.date_key = d.date_key
