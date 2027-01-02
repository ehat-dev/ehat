{{ config(materialized='view') }}

select
    {{ to_int('stopid') }} as muni_stop_id,
    {{ norm_str('stopname') }} as stop_name,
    {{ norm_upper('onstreet') }} as on_street,
    {{ norm_upper('atstreet') }} as at_street,
    {{ to_dbl('latitude') }} as latitude,
    {{ to_dbl('longitude') }} as longitude,
    nullif({{ to_int('supervisor_district') }}, 0) as supervisor_district_num,
    {{ norm_str('serviceplanningstoptype') }} as stop_type,
    {{ to_int('accessibilitymask') }} as accessibility_mask,
    {{ norm_str('orientation') }} as orientation
from {{ source('sf_civic_raw', 'raw_muni_stops') }}
where {{ to_int('stopid') }} is not null
