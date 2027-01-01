{{ config(materialized='view') }}

select
    {{ norm_str('post_id') }} as post_id,
    nullif({{ to_int('street_seg_ctrln_id') }}, 0) as block_cnn,
    {{ norm_upper('street_name') }} as street_name,
    {{ to_int('street_num') }} as street_num,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ norm_upper('cap_color') }} as cap_color,
    {{ norm_upper('meter_type') }} as meter_type,
    {{ norm_str('meter_vendor') }} as meter_vendor,
    {{ norm_upper('active_meter_flag') }} as active_meter_flag,
    {{ norm_upper('on_offstreet_type') }} as on_offstreet_type,
    {{ norm_str('pm_district_id') }} as pm_district_id,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude
from {{ source('sf_civic_raw', 'raw_parking_meters') }}
where {{ norm_str('post_id') }} is not null
