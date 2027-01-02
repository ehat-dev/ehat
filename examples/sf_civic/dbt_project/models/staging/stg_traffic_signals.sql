{{ config(materialized='view') }}

select
    {{ to_int('objectid') }} as signal_object_id,
    {{ to_int('cnn') }} as intersection_cnn,
    {{ norm_neighborhood('analysis_neighborhood') }} as neighborhood_name,
    {{ norm_upper('aps') }} as aps_flag,
    {{ norm_upper('ped_signal') }} as ped_signal_flag,
    {{ norm_upper('ped_actuat') }} as ped_actuated_flag,
    {{ norm_upper('caltrans') }} as caltrans_flag,
    {{ norm_str('ic_make') }} as controller_make,
    {{ norm_str('model') }} as controller_model
from {{ source('sf_civic_raw', 'raw_traffic_signals') }}
where {{ to_int('cnn') }} is not null
