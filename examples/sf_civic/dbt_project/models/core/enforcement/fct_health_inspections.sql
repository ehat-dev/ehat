{{ config(materialized='incremental', unique_key='health_inspection_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Public health facility inspections, with no facility identity.
select
    health_inspection_id,
    inspection_date,
    weather_date,
    publisher_period,
    health_district,
    facility_type,
    inspection_type,
    total_time,
    outcome,
    has_outcome,
    is_closure,
    is_conditional_pass,
    violation_count,
    has_violations,
    geo_id,
    tenant_id,
    'DPH' as department_code
from {{ ref('int_health_inspections') }}
