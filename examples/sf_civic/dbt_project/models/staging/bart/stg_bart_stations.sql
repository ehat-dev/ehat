{{ config(materialized='view') }}

select
    {{ norm_upper('stop_id') }} as station_code,
    {{ norm_str('stop_name') }} as station_name,
    {{ to_dbl('stop_lat') }} as latitude,
    {{ to_dbl('stop_lon') }} as longitude
from {{ source('sf_civic_raw', 'raw_bart_stations') }}
where {{ norm_str('stop_id') }} is not null
