{{ config(materialized='view') }}

select
    {{ norm_str('unique_identifier') }} as permit_segment_id,
    {{ norm_str('permit_number') }} as permit_number,
    {{ to_int('cnn') }} as cnn,
    {{ norm_str('permit_type') }} as permit_type,
    {{ norm_upper('status') }} as permit_status,
    {{ to_dt('approved_date') }} as approved_date,
    {{ to_dt('permit_start_date') }} as permit_start_date,
    {{ to_dt('permit_end_date') }} as permit_end_date,
    {{ norm_str('permit_zipcode') }} as zip_code,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude
from {{ source('sf_civic_raw', 'raw_street_use_permits') }}
where {{ norm_str('unique_identifier') }} is not null
  and {{ to_dt('permit_start_date') }} is not null
