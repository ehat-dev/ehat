{{ config(materialized='view') }}

select *
from (
    select
        {{ norm_str('station_hour_id') }} as station_hour_id,
        {{ to_dt('exit_date') }} as exit_date,
        {{ to_int('exit_hour') }} as exit_hour,
        {{ to_dt('service_date') }} as service_date,
        {{ norm_upper('station_code') }} as station_code,
        {{ to_int('entries') }} as entries,
        {{ to_int('exits') }} as exits
    from {{ source('sf_civic_raw', 'raw_bart_station_hourly') }}
) typed
where station_hour_id is not null
  and exit_date is not null
  and entries + exits > 0
