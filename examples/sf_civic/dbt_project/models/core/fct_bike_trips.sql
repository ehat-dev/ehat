{{ config(materialized='incremental', unique_key='ride_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Bay Wheels bike share trips normalized to origin/destination surrogate keys
-- (start_geo_id, end_geo_id -> dim_geo_hierarchy) and origin tenant_id.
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
    start_geo_id,
    end_geo_id,
    tenant_id,
    start_lat,
    start_lon,
    end_lat,
    end_lon
from {{ ref('int_bike_trips') }}
