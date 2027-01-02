{{ config(materialized='table') }}

-- Legacy Mart #1:
-- Daily safety & civic pulse rolled up by street block / neighborhood / precinct / weather.
with geo as (
    select
        g.geo_id as geo_id,
        g.block_cnn as block_cnn,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(pr.precinct_name, 'UNKNOWN') as precinct_name
    from {{ ref('dim_geo_hierarchy') }} g
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_police_precincts') }} pr
        on g.precinct_id = pr.precinct_id
),
crashes as (
    select
        f.collision_date as metric_date,
        g.block_cnn as block_cnn,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
        f.tenant_id as tenant_id,
        count(*) as crash_count,
        sum(f.number_injured) as injuries_total,
        sum(f.number_killed) as fatalities_total,
        sum(f.involves_pedestrian) as pedestrian_crashes,
        sum(f.involves_cyclist) as cyclist_crashes
    from {{ ref('fct_traffic_crashes') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
),
sfpd as (
    select
        f.incident_date as metric_date,
        g.block_cnn as block_cnn,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
        f.tenant_id as tenant_id,
        count(distinct f.incident_id) as sfpd_incident_count
    from {{ ref('fct_sfpd_incidents') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
),
cases311 as (
    select
        f.opened_date as metric_date,
        g.block_cnn as block_cnn,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
        f.tenant_id as tenant_id,
        count(*) as cases_311_opened,
        sum(f.is_closed) as cases_311_closed,
        sum(coalesce(f.resolution_hours, 0.0)) as sum_resolution_hours,
        count(f.resolution_hours) as cnt_resolved_with_hours
    from {{ ref('fct_311_cases') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
),
fire as (
    select
        f.call_date as metric_date,
        g.block_cnn as block_cnn,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
        f.tenant_id as tenant_id,
        count(*) as fire_ems_dispatches,
        sum(coalesce(f.response_time_seconds, 0)) as sum_response_seconds,
        count(f.response_time_seconds) as cnt_response_timed
    from {{ ref('fct_fire_ems_calls') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
),
keys as (
    select metric_date, block_cnn, neighborhood_name, precinct_name, tenant_id from crashes
    union distinct
    select metric_date, block_cnn, neighborhood_name, precinct_name, tenant_id from sfpd
    union distinct
    select metric_date, block_cnn, neighborhood_name, precinct_name, tenant_id from cases311
    union distinct
    select metric_date, block_cnn, neighborhood_name, precinct_name, tenant_id from fire
)

select
    k.metric_date as metric_date,
    k.block_cnn as block_cnn,
    b.street_name as street_name,
    b.has_bike_lane as has_bike_lane,
    k.neighborhood_name as neighborhood_name,
    k.precinct_name as precinct_name,
    k.tenant_id as tenant_id,
    w.weather_regime as weather_regime,
    w.is_rainy_day as is_rainy_day,
    coalesce(c.crash_count, 0) as crash_count,
    coalesce(c.injuries_total, 0) as injuries_total,
    coalesce(c.fatalities_total, 0) as fatalities_total,
    coalesce(c.pedestrian_crashes, 0) as pedestrian_crashes,
    coalesce(c.cyclist_crashes, 0) as cyclist_crashes,
    coalesce(s.sfpd_incident_count, 0) as sfpd_incident_count,
    coalesce(c3.cases_311_opened, 0) as cases_311_opened,
    coalesce(c3.cases_311_closed, 0) as cases_311_closed,
    coalesce(c3.sum_resolution_hours, 0.0) as sum_resolution_hours,
    coalesce(c3.cnt_resolved_with_hours, 0) as cnt_resolved_with_hours,
    coalesce(f.fire_ems_dispatches, 0) as fire_ems_dispatches,
    coalesce(f.sum_response_seconds, 0) as sum_response_seconds,
    coalesce(f.cnt_response_timed, 0) as cnt_response_timed
from keys k
left join crashes c
    on k.metric_date = c.metric_date
   and coalesce(k.block_cnn, -1) = coalesce(c.block_cnn, -1)
   and k.neighborhood_name = c.neighborhood_name
   and k.precinct_name = c.precinct_name
   and k.tenant_id = c.tenant_id
left join sfpd s
    on k.metric_date = s.metric_date
   and coalesce(k.block_cnn, -1) = coalesce(s.block_cnn, -1)
   and k.neighborhood_name = s.neighborhood_name
   and k.precinct_name = s.precinct_name
   and k.tenant_id = s.tenant_id
left join cases311 c3
    on k.metric_date = c3.metric_date
   and coalesce(k.block_cnn, -1) = coalesce(c3.block_cnn, -1)
   and k.neighborhood_name = c3.neighborhood_name
   and k.precinct_name = c3.precinct_name
   and k.tenant_id = c3.tenant_id
left join fire f
    on k.metric_date = f.metric_date
   and coalesce(k.block_cnn, -1) = coalesce(f.block_cnn, -1)
   and k.neighborhood_name = f.neighborhood_name
   and k.precinct_name = f.precinct_name
   and k.tenant_id = f.tenant_id
left join {{ ref('dim_street_blocks') }} b
    on k.block_cnn = b.block_cnn
left join {{ ref('dim_weather_daily') }} w
    on k.metric_date = w.weather_date
