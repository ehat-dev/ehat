{{ config(materialized='incremental', unique_key='eviction_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- SF Rent Board eviction notices normalized to surrogate geo_id -> dim_geo_hierarchy and tenant_id.
select
    eviction_id,
    file_date,
    weather_date,
    geo_id,
    tenant_id,
    zip_code,
    is_non_payment,
    is_breach,
    is_nuisance,
    is_owner_move_in,
    is_ellis_act,
    is_capital_improvement,
    latitude,
    longitude
from {{ ref('int_evictions') }}
