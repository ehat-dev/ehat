{{ config(materialized='incremental', unique_key='health_inspection_id') }}

-- Health inspections carry neighborhood and district only, so geography stops at that grain.
with src as (
    select
        health_inspection_id,
        inspection_date,
        health_district,
        health_subdistrict,
        facility_type,
        inspection_type,
        inspection_frequency_type,
        total_time_reported,
        outcome,
        violation_count,
        neighborhood_name,
        district_num
    from {{ ref('stg_health_inspections') }}
),
{{ enforcement_locate('src', ['health_inspection_id', 'inspection_date', 'health_district', 'health_subdistrict', 'facility_type', 'inspection_type', 'inspection_frequency_type', 'total_time_reported', 'outcome', 'violation_count', 'neighborhood_name', 'district_num'], block_from='none') }}

select
    l.health_inspection_id as health_inspection_id,
    l.inspection_date as inspection_date,
    l.health_district as health_district,
    l.health_subdistrict as health_subdistrict,
    l.facility_type as facility_type,
    l.inspection_type as inspection_type,
    l.inspection_frequency_type as inspection_frequency_type,
    l.outcome as outcome,
    l.violation_count as violation_count,
    w.weather_date as weather_date,
    case when l.total_time_reported >= 0 then l.total_time_reported end as total_time,
    case when l.inspection_date < {{ to_dt("'2025-07-01'") }} then 'before_2025_07_01' else 'from_2025_07_01' end as publisher_period,
    {{ bool_flag("l.outcome is not null") }} as has_outcome,
    {{ bool_flag("coalesce(l.outcome, '') = 'Closure'") }} as is_closure,
    {{ bool_flag("coalesce(l.outcome, '') = 'Conditional Pass'") }} as is_conditional_pass,
    {{ bool_flag("l.violation_count is not null") }} as has_violations,
    l.block_cnn as block_cnn,
    l.neighborhood_id as neighborhood_id,
    l.precinct_id as precinct_id,
    l.supervisor_district_num as supervisor_district_num,
    {{ enforcement_geo_id() }} as geo_id,
    l.tenant_id as tenant_id
from located l
left join {{ ref('dim_weather_daily') }} w
    on l.inspection_date = w.weather_date
