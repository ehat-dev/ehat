{{ config(materialized='incremental', unique_key='dispatch_row_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- SF Fire & EMS dispatched calls with response-time SLAs normalized to surrogate geo_id -> dim_geo_hierarchy
-- and tenant_id.
select
    dispatch_row_id,
    call_number,
    incident_number,
    unit_id,
    unit_type,
    call_type,
    call_type_group,
    priority,
    final_priority,
    call_date,
    weather_date,
    received_ts,
    dispatch_ts,
    on_scene_ts,
    available_ts,
    dispatch_delay_seconds,
    response_time_seconds,
    geo_id,
    tenant_id,
    battalion,
    station_area,
    zip_code,
    is_als_unit,
    number_of_alarms,
    normalized_address,
    latitude,
    longitude,
    'FIR' as department_code
from {{ ref('int_fire_ems_calls') }}
