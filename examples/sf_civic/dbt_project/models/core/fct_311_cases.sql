{{ config(materialized='incremental', unique_key='case_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- SF 311 cases within the active preset window (opened_date >= sf_civic_window_start),
-- normalized to surrogate geo_id -> dim_geo_hierarchy and tenant_id.
select
    case_id,
    opened_ts,
    opened_date,
    weather_date,
    closed_ts,
    closed_date,
    updated_ts,
    updated_date,
    is_closed,
    resolution_seconds,
    resolution_hours,
    geo_id,
    tenant_id,
    status_description,
    agency_responsible,
    service_name,
    service_subtype,
    intake_source,
    normalized_address,
    latitude,
    longitude,
    'DPW' as department_code
from {{ ref('int_311_cases') }}
where opened_date >= {{ to_dt("'" ~ var('sf_civic_window_start') ~ "'") }}
