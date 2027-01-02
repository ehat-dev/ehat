{{ config(materialized='incremental', unique_key='od_hour_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- A trip belongs to the tenant and geography of its origin station, or of its destination when the origin is
-- outside San Francisco. Every kept pair has at least one San Francisco end.
with joined as (
    select
        t.od_hour_id as od_hour_id,
        t.exit_date as exit_date,
        t.exit_hour as exit_hour,
        t.service_date as service_date,
        t.origin_station as origin_station,
        t.destination_station as destination_station,
        case when o.is_sf_station = 1 then o.geo_id else d.geo_id end as geo_id,
        case when o.is_sf_station = 1 then o.tenant_id else d.tenant_id end as tenant_id,
        o.is_sf_station as origin_is_sf,
        d.is_sf_station as destination_is_sf,
        o.is_downtown_station as origin_is_downtown,
        d.is_downtown_station as destination_is_downtown,
        o.is_sfo_airport as origin_is_sfo,
        d.is_sfo_airport as destination_is_sfo,
        t.trip_count as trip_count
    from {{ ref('stg_bart_od_hourly') }} t
    left join {{ ref('int_bart_stations') }} o
        on t.origin_station = o.station_code
    left join {{ ref('int_bart_stations') }} d
        on t.destination_station = d.station_code
)

select
    od_hour_id,
    exit_date,
    exit_hour,
    {{ bart_hour_ts('exit_date', 'exit_hour') }} as exit_hour_ts,
    service_date,
    {{ bart_day_type('service_date') }} as day_type,
    {{ bart_time_period('service_date', 'exit_hour') }} as time_period,
    origin_station,
    destination_station,
    case
        when origin_station = destination_station then 'same_station'
        when origin_is_sf = 1 and destination_is_sf = 1 then 'within_sf'
        when origin_is_sf = 1 then 'sf_to_outside'
        else 'outside_to_sf'
    end as sf_flow,
    case
        when destination_is_downtown = 1 and origin_is_downtown = 0 then 'downtown_inbound'
        when origin_is_downtown = 1 and destination_is_downtown = 0 then 'downtown_outbound'
        else 'other'
    end as downtown_direction,
    {{ bool_flag('origin_is_sfo = 1 or destination_is_sfo = 1') }} as is_sfo_airport_trip,
    geo_id,
    tenant_id,
    trip_count
from joined
