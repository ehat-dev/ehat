{{ config(materialized='view') }}

with src as (
    select
        {{ norm_str('reference_number') }} as r_reference_number,
        {{ norm_str('reference_number_type') }} as r_reference_number_type,
        {{ norm_str('parcel_number') }} as r_parcel_number,
        {{ norm_str('eas_baseid') }} as r_eas_baseid,
        {{ norm_str('code') }} as r_code,
        {{ norm_str('inspection_description') }} as r_inspection_description,
        {{ norm_str('result') }} as r_result,
        {{ norm_str('ampm') }} as r_ampm,
        {{ norm_str('scheduled_date') }} as r_scheduled_date,
        {{ norm_str('rescheduled_date') }} as r_rescheduled_date,
        {{ norm_str('appointment_date') }} as r_appointment_date,
        {{ norm_str('request_date') }} as r_request_date,
        {{ norm_str('request_taken_date') }} as r_request_taken_date,
        {{ norm_str('bid_district') }} as r_bid_district,
        {{ norm_str('zip_code') }} as r_zip_code,
        {{ norm_str('analysis_neighborhood') }} as r_analysis_neighborhood,
        {{ norm_str('supervisor_district') }} as r_supervisor_district,
        {{ norm_str('latitude') }} as r_latitude,
        {{ norm_str('longitude') }} as r_longitude
    from {{ source('sf_civic_raw', 'raw_building_inspections') }}
),
numbered as (
    select
        r_reference_number,
        r_reference_number_type,
        r_parcel_number,
        r_eas_baseid,
        r_code,
        r_inspection_description,
        r_result,
        r_ampm,
        r_scheduled_date,
        r_rescheduled_date,
        r_appointment_date,
        r_request_date,
        r_request_taken_date,
        r_bid_district,
        r_zip_code,
        r_analysis_neighborhood,
        r_supervisor_district,
        r_latitude,
        r_longitude,
        row_number() over (
            partition by r_reference_number, r_reference_number_type, r_parcel_number, r_eas_baseid, r_code, r_inspection_description, r_result, r_ampm, r_scheduled_date, r_rescheduled_date, r_appointment_date, r_request_date, r_request_taken_date, r_bid_district, r_zip_code, r_analysis_neighborhood, r_supervisor_district, r_latitude, r_longitude
            order by r_reference_number
        ) as duplicate_seq
    from src
)

select
    {{ enforcement_row_id(['r_reference_number', 'r_reference_number_type', 'r_parcel_number', 'r_eas_baseid', 'r_code', 'r_inspection_description', 'r_result', 'r_ampm', 'r_scheduled_date', 'r_rescheduled_date', 'r_appointment_date', 'r_request_date', 'r_request_taken_date', 'r_bid_district', 'r_zip_code', 'r_analysis_neighborhood', 'r_supervisor_district', 'r_latitude', 'r_longitude'], 'duplicate_seq') }} as inspection_id,
    duplicate_seq,
    r_reference_number as reference_number,
    lower(r_reference_number_type) as reference_number_type,
    {{ parcel_normalize('r_parcel_number') }} as parcel_number,
    {{ to_int('r_eas_baseid') }} as eas_base_id,
    r_code as inspection_code,
    r_inspection_description as inspection_description,
    upper(r_result) as result,
    upper(r_ampm) as am_pm,
    {{ to_dt('r_scheduled_date') }} as scheduled_date,
    {{ to_dt('r_rescheduled_date') }} as rescheduled_date,
    {{ to_dt('r_appointment_date') }} as appointment_date,
    {{ to_dt('r_request_date') }} as request_date,
    {{ to_dt('r_request_taken_date') }} as request_taken_date,
    r_bid_district as bid_district,
    r_zip_code as zip_code,
    {{ norm_neighborhood('r_analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('r_supervisor_district') }}, 0) as district_num,
    {{ to_dbl('r_latitude') }} as latitude,
    {{ to_dbl('r_longitude') }} as longitude
from numbered
where {{ to_dt('r_appointment_date') }} is not null
