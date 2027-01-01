{{ config(materialized='table') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- SFMTA Muni transit stops normalized to surrogate geo_id -> dim_geo_hierarchy.
select
    muni_stop_id,
    stop_name,
    on_street,
    at_street,
    latitude,
    longitude,
    geo_id,
    stop_type,
    accessibility_mask,
    orientation,
    'MTA' as department_code
from {{ ref('int_muni_stops') }}
