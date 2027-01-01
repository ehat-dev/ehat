{{ config(materialized='incremental', unique_key='ride_id') }}

-- Bay Wheels bike share trips with both origin and destination snapped onto nearest SF street blocks
-- via 3x3 cell distance search, computing both start_geo_id and end_geo_id while keeping origin tenant_id.
with dedup as (
    select *
    from (
        select
            *,
            row_number() over (
                partition by ride_id
                order by started_ts desc nulls last, ended_ts desc nulls last, ride_id asc
            ) as rn
        from {{ ref('stg_bike_trips') }}
    ) t
    where rn = 1
),
{{ nearest_block_by_geo('dedup', 'start_lat', 'start_lon', 'start_nearest') }},
{{ nearest_block_by_geo('dedup', 'end_lat', 'end_lon', 'end_nearest') }},
resolved as (
    select
        t.ride_id as ride_id,
        t.rideable_type as rideable_type,
        t.is_electric_bike as is_electric_bike,
        t.rider_type as rider_type,
        {{ bool_flag("t.rider_type = 'member'") }} as is_member_ride,
        t.started_ts as started_ts,
        t.trip_date as trip_date,
        w.weather_date as weather_date,
        t.ended_ts as ended_ts,
        t.ended_date as ended_date,
        case
            when t.ended_ts is not null and t.started_ts is not null and t.ended_ts >= t.started_ts
            then {{ diff_seconds('t.started_ts', 't.ended_ts') }}
            else null
        end as duration_seconds,
        t.start_station_id as start_station_id,
        t.start_station_name as start_station_name,
        t.end_station_id as end_station_id,
        t.end_station_name as end_station_name,
        gs.mapped_block_cnn as start_block_cnn,
        bs.neighborhood_id as start_neighborhood_id,
        bs.precinct_id as start_precinct_id,
        bs.supervisor_district_num as start_supervisor_district_num,
        ge.mapped_block_cnn as end_block_cnn,
        be.neighborhood_id as end_neighborhood_id,
        be.precinct_id as end_precinct_id,
        be.supervisor_district_num as end_supervisor_district_num,
        coalesce(nullif(bs.tenant_id, ''), 'tenant_sf_citywide') as tenant_id,
        t.start_lat as start_lat,
        t.start_lon as start_lon,
        t.end_lat as end_lat,
        t.end_lon as end_lon
    from dedup t
    left join start_nearest gs
        on t.start_lat = gs.src_lat
       and t.start_lon = gs.src_lon
    left join end_nearest ge
        on t.end_lat = ge.src_lat
       and t.end_lon = ge.src_lon
    left join {{ ref('dim_street_blocks') }} bs
        on gs.mapped_block_cnn = bs.block_cnn
    left join {{ ref('dim_street_blocks') }} be
        on ge.mapped_block_cnn = be.block_cnn
    left join {{ ref('dim_weather_daily') }} w
        on t.trip_date = w.weather_date
)

select
    ride_id,
    rideable_type,
    is_electric_bike,
    rider_type,
    is_member_ride,
    started_ts,
    trip_date,
    weather_date,
    ended_ts,
    ended_date,
    duration_seconds,
    start_station_id,
    start_station_name,
    end_station_id,
    end_station_name,
    start_block_cnn,
    start_neighborhood_id,
    start_precinct_id,
    start_supervisor_district_num,
    {{ geo_surrogate_id('start_block_cnn', 'start_neighborhood_id', 'start_precinct_id', 'start_supervisor_district_num') }} as start_geo_id,
    end_block_cnn,
    end_neighborhood_id,
    end_precinct_id,
    end_supervisor_district_num,
    {{ geo_surrogate_id('end_block_cnn', 'end_neighborhood_id', 'end_precinct_id', 'end_supervisor_district_num') }} as end_geo_id,
    tenant_id,
    start_lat,
    start_lon,
    end_lat,
    end_lon
from resolved
