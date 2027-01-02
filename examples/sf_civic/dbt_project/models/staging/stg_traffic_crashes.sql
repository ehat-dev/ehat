{{ config(materialized='view') }}

select
    {{ norm_str('unique_id') }} as crash_id,
    {{ norm_str('case_id_pkey') }} as case_id,
    {{ to_int('cnn_intrsctn_fkey') }} as intersection_cnn,
    {{ to_ts('collision_datetime') }} as collision_ts,
    coalesce({{ to_dt('collision_datetime') }}, {{ to_dt('collision_date') }}) as collision_date,
    {{ norm_str('collision_severity') }} as collision_severity,
    coalesce({{ to_int('number_injured') }}, 0) as number_injured,
    coalesce({{ to_int('number_killed') }}, 0) as number_killed,
    {{ norm_str('type_of_collision') }} as collision_type,
    {{ norm_str('dph_col_grp') }} as dph_collision_group,
    {{ norm_str('dph_col_grp_description') }} as dph_collision_group_desc,
    {{ norm_str('party1_type') }} as party1_type,
    {{ norm_str('party2_type') }} as party2_type,
    {{ norm_str('party_at_fault') }} as party_at_fault,
    {{ norm_str('ped_action') }} as pedestrian_action,
    {{ norm_str('lighting') }} as lighting_condition,
    {{ norm_str('weather_1') }} as crash_weather,
    {{ norm_str('road_surface') }} as road_surface,
    {{ norm_str('control_device') }} as control_device,
    {{ norm_upper('primary_rd') }} as primary_road,
    {{ norm_upper('secondary_rd') }} as secondary_road,
    {{ norm_upper('intersection') }} as intersection_label,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    {{ norm_precinct('police_district') }} as precinct_name,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ to_dbl('tb_latitude') }} as latitude,
    {{ to_dbl('tb_longitude') }} as longitude,
    {{ to_ts('data_updated_at') }} as updated_ts
from {{ source('sf_civic_raw', 'raw_traffic_crashes') }}
where {{ norm_str('unique_id') }} is not null
  and coalesce({{ to_dt('collision_datetime') }}, {{ to_dt('collision_date') }}) is not null
