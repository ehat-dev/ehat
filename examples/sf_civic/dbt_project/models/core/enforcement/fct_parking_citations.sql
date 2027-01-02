{{ config(materialized='incremental', unique_key='citation_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Sampled parking citations, one row per citation.
select
    citation_id,
    issued_ts,
    issued_date,
    weather_date,
    issued_local_hour,
    violation_code,
    violation_desc,
    cited_block_side,
    plate_state,
    fine_amount_usd,
    is_fined,
    has_plate_state,
    is_out_of_state,
    is_street_cleaning,
    latitude,
    longitude,
    geo_id,
    tenant_id,
    'MTA' as department_code
from {{ ref('int_parking_citations') }}
