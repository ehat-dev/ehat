{{ config(materialized='view') }}

select
    {{ norm_str('rowid') }} as dispatch_row_id,
    {{ norm_str('call_number') }} as call_number,
    {{ norm_str('incident_number') }} as incident_number,
    {{ norm_str('unit_id') }} as unit_id,
    {{ norm_str('unit_type') }} as unit_type,
    {{ norm_str('call_type') }} as call_type,
    {{ norm_str('call_type_group') }} as call_type_group,
    {{ norm_str('priority') }} as priority,
    {{ norm_str('final_priority') }} as final_priority,
    {{ to_ts('received_dttm') }} as received_ts,
    coalesce({{ to_dt('received_dttm') }}, {{ to_dt('call_date') }}) as call_date,
    {{ to_ts('dispatch_dttm') }} as dispatch_ts,
    {{ to_ts('response_dttm') }} as response_ts,
    {{ to_ts('on_scene_dttm') }} as on_scene_ts,
    {{ to_ts('transport_dttm') }} as transport_ts,
    {{ to_ts('available_dttm') }} as available_ts,
    {{ norm_upper('address') }} as normalized_address,
    {{ norm_str('battalion') }} as battalion,
    {{ norm_str('station_area') }} as station_area,
    {{ norm_neighborhood('neighborhoods_analysis_boundaries') }} as neighborhood_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ norm_str('zipcode_of_incident') }} as zip_code,
    {{ to_bool_flag('als_unit') }} as is_als_unit,
    coalesce({{ to_int('number_of_alarms') }}, 1) as number_of_alarms,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude
from {{ source('sf_civic_raw', 'raw_fire_ems_calls') }}
where {{ norm_str('rowid') }} is not null
  and coalesce({{ to_dt('received_dttm') }}, {{ to_dt('call_date') }}) is not null
