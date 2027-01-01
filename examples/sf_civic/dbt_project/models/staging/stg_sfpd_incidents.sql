{{ config(materialized='view') }}

select
    {{ norm_str('row_id') }} as incident_row_id,
    {{ norm_str('incident_id') }} as incident_id,
    {{ norm_str('incident_number') }} as incident_number,
    {{ to_ts('incident_datetime') }} as incident_ts,
    coalesce({{ to_dt('incident_datetime') }}, {{ to_dt('incident_date') }}) as incident_date,
    {{ to_ts('report_datetime') }} as report_ts,
    {{ to_dt('report_datetime') }} as report_date,
    {{ norm_str('incident_category') }} as incident_category,
    {{ norm_str('incident_subcategory') }} as incident_subcategory,
    {{ norm_str('incident_description') }} as incident_description,
    {{ norm_str('resolution') }} as resolution,
    {{ norm_str('report_type_code') }} as report_type_code,
    {{ to_bool_flag('filed_online') }} as is_filed_online,
    {{ to_int('cnn') }} as cnn,
    {{ norm_upper('intersection') }} as intersection_label,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    {{ norm_precinct('police_district') }} as precinct_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude
from {{ source('sf_civic_raw', 'raw_sfpd_incidents') }}
where {{ norm_str('row_id') }} is not null
  and coalesce({{ to_dt('incident_datetime') }}, {{ to_dt('incident_date') }}) is not null
