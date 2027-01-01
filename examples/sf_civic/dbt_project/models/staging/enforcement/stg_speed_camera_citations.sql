{{ config(materialized='view') }}

-- Only direction, hundred block, side and street are retained at ingestion.
select
    {{ to_dt('enforcement_date') }} as enforcement_date,
    {{ norm_str('site_id') }} as site_id,
    concat(direction, ' ', block_start, ' block of ', street_name) as camera_location,
    {{ to_int('block_start') }} as block_start,
    street_side,
    {{ enforcement_street_name('street_name') }} as street_name,
    {{ norm_str('enforcement_type') }} as enforcement_type,
    {{ to_int('issued_warnings') }} as warnings_issued,
    {{ to_int('issued_citations') }} as citations_issued,
    {{ to_int('posted_speed') }} as posted_speed_mph,
    {{ to_dbl('avg_issued_speed') }} as avg_issued_speed_mph,
    {{ to_int('over_11_15_mph') }} as over_11_15_mph,
    {{ to_int('over_16_20_mph') }} as over_16_20_mph,
    {{ to_int('over_21_plus_mph') }} as over_21_plus_mph,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as district_num,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude
from {{ source('sf_civic_raw', 'raw_speed_camera_citations') }}
where {{ norm_str('site_id') }} is not null
  and {{ to_dt('enforcement_date') }} is not null
