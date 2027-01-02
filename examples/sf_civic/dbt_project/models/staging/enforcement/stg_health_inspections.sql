{{ config(materialized='view') }}

with src as (
    select
        {{ norm_str('inspection_date') }} as r_inspection_date,
        {{ norm_str('district') }} as r_district,
        {{ norm_str('subdistrict') }} as r_subdistrict,
        {{ norm_str('facility_type') }} as r_facility_type,
        {{ norm_str('inspection_type') }} as r_inspection_type,
        {{ norm_str('inspection_frequency_type') }} as r_inspection_frequency_type,
        {{ norm_str('total_time') }} as r_total_time,
        {{ norm_str('facility_rating_status') }} as r_facility_rating_status,
        {{ norm_str('violation_count') }} as r_violation_count,
        {{ norm_str('analysis_neighborhood') }} as r_analysis_neighborhood,
        {{ norm_str('supervisor_district') }} as r_supervisor_district
    from {{ source('sf_civic_raw', 'raw_health_inspections') }}
),
numbered as (
    select
        r_inspection_date,
        r_district,
        r_subdistrict,
        r_facility_type,
        r_inspection_type,
        r_inspection_frequency_type,
        r_total_time,
        r_facility_rating_status,
        r_violation_count,
        r_analysis_neighborhood,
        r_supervisor_district,
        row_number() over (
            partition by r_inspection_date, r_district, r_subdistrict, r_facility_type, r_inspection_type, r_inspection_frequency_type, r_total_time, r_facility_rating_status, r_violation_count, r_analysis_neighborhood, r_supervisor_district
            order by r_inspection_date
        ) as duplicate_seq
    from src
)

select
    {{ enforcement_row_id(['r_inspection_date', 'r_district', 'r_subdistrict', 'r_facility_type', 'r_inspection_type', 'r_inspection_frequency_type', 'r_total_time', 'r_facility_rating_status', 'r_violation_count', 'r_analysis_neighborhood', 'r_supervisor_district'], 'duplicate_seq') }} as health_inspection_id,
    duplicate_seq,
    {{ to_dt('r_inspection_date') }} as inspection_date,
    r_district as health_district,
    r_subdistrict as health_subdistrict,
    r_facility_type as facility_type,
    r_inspection_type as inspection_type,
    r_inspection_frequency_type as inspection_frequency_type,
    {{ to_int('r_total_time') }} as total_time_reported,
    r_facility_rating_status as outcome,
    {{ to_int('r_violation_count') }} as violation_count,
    {{ norm_neighborhood('r_analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('r_supervisor_district') }}, 0) as district_num
from numbered
where {{ to_dt('r_inspection_date') }} is not null
