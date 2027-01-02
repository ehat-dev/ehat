{{ config(materialized='view') }}

-- The publisher writes some explicit zero rows from mid-2025; absent pairs mean zero as well.
select *
from (
    select
        {{ norm_str('od_hour_id') }} as od_hour_id,
        {{ to_dt('exit_date') }} as exit_date,
        {{ to_int('exit_hour') }} as exit_hour,
        {{ to_dt('service_date') }} as service_date,
        {{ norm_upper('origin_station') }} as origin_station,
        {{ norm_upper('destination_station') }} as destination_station,
        {{ to_int('trip_count') }} as trip_count
    from {{ source('sf_civic_raw', 'raw_bart_od_hourly') }}
) typed
where od_hour_id is not null
  and exit_date is not null
  and trip_count > 0
