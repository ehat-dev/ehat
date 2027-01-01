{{ config(materialized='view') }}

select
    {{ norm_str('src.ride_id') }} as ride_id,
    lower({{ norm_str('src.rideable_type') }}) as rideable_type,
    {{ bool_flag("lower(coalesce(" ~ norm_str('src.rideable_type') ~ ", '')) like '%electric%'") }} as is_electric_bike,
    lower({{ norm_str('src.member_casual') }}) as rider_type,
    {{ to_ts('src.started_at') }} as started_ts,
    {{ to_dt('src.started_at') }} as trip_date,
    {{ to_ts('src.ended_at') }} as ended_ts,
    {{ to_dt('src.ended_at') }} as ended_date,
    {{ norm_str('src.start_station_id') }} as start_station_id,
    {{ norm_str('src.start_station_name') }} as start_station_name,
    {{ norm_str('src.end_station_id') }} as end_station_id,
    {{ norm_str('src.end_station_name') }} as end_station_name,
    {{ to_dbl('src.start_lat') }} as start_lat,
    {{ to_dbl('src.start_lng') }} as start_lon,
    {{ to_dbl('src.end_lat') }} as end_lat,
    {{ to_dbl('src.end_lng') }} as end_lon
from {{ source('sf_civic_raw', 'raw_bike_trips') }} src
where {{ norm_str('src.ride_id') }} is not null
  and {{ to_dt('src.started_at') }} is not null
