{{ config(materialized='view') }}

select
    {{ norm_str('src.service_request_id') }} as case_id,
    {{ to_ts('src.requested_datetime') }} as opened_ts,
    {{ to_dt('src.requested_datetime') }} as opened_date,
    {{ to_ts('src.closed_date') }} as closed_ts,
    {{ to_dt('src.closed_date') }} as closed_date,
    {{ to_ts('src.updated_datetime') }} as updated_ts,
    {{ to_dt('src.updated_datetime') }} as updated_date,
    {{ norm_str('src.status_description') }} as status_description,
    {{ norm_str('src.agency_responsible') }} as agency_responsible,
    {{ norm_str('src.service_name') }} as service_name,
    {{ norm_str('src.service_subtype') }} as service_subtype,
    {{ norm_str('src.service_details') }} as service_details,
    {{ norm_upper('src.address') }} as normalized_address,
    {{ street_before_comma(norm_upper('src.address')) }} as street_address,
    {{ norm_upper('src.street') }} as street_name,
    {{ norm_neighborhood('src.analysis_neighborhood') }} as neighborhood_name,
    {{ norm_precinct('src.police_district') }} as precinct_name,
    nullif({{ to_int('src.supervisor_district') }}, 0) as supervisor_district_num,
    {{ norm_str('src.source') }} as intake_source,
    {{ to_dbl('src.lat') }} as latitude,
    {{ to_dbl('src.long') }} as longitude
from {{ source('sf_civic_raw', 'raw_311_cases') }} src
where {{ norm_str('src.service_request_id') }} is not null
  and {{ to_dt('src.requested_datetime') }} is not null
