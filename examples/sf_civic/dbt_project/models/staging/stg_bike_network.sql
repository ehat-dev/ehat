{{ config(materialized='view') }}

select
    {{ to_int('objectid') }} as bike_segment_id,
    nullif({{ to_int('cnn') }}, 0) as block_cnn,
    {{ norm_upper('streetname') }} as street_name,
    {{ norm_upper('from_st') }} as from_street,
    {{ norm_upper('to_st') }} as to_street,
    {{ norm_upper('facility_t') }} as facility_type,
    {{ norm_upper('buffered') }} as buffered_flag,
    {{ norm_upper('raised') }} as raised_flag,
    {{ norm_upper('greenwave') }} as greenwave_flag,
    {{ norm_upper('sharrow') }} as sharrow_flag,
    {{ norm_upper('contraflow') }} as contraflow_flag,
    -- DataSF ygmz-vaxd `length` is in miles; convert cleanly to feet
    {{ to_dbl('length') }} * 5280.0 as segment_length_ft,
    nullif({{ to_int('install_yr') }}, 0) as install_year,
    {{ norm_str('symbology') }} as symbology
from {{ source('sf_civic_raw', 'raw_bike_network') }}
where nullif({{ to_int('cnn') }}, 0) is not null
