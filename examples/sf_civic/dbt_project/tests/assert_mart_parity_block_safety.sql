-- Fails if legacy_mart_block_safety_daily diverges from core facts, dim_street_blocks, or dim_weather_daily
-- at FULL grain (metric_date, block_cnn, neighborhood_name, precinct_name, tenant_id):
-- checks duplicate grain keys, missing/extra keys (including tenant reassignment!), every measure,
-- and block/weather attributes (street_name, has_bike_lane, weather_regime, is_rainy_day).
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
        coalesce(g.block_cnn, -1) as block_cnn_key,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
        f.tenant_id as tenant_id,
        count(*) as crash_count,
        coalesce(sum(f.number_injured), 0) as injuries_total,
        coalesce(sum(f.number_killed), 0) as fatalities_total,
        coalesce(sum(f.involves_pedestrian), 0) as pedestrian_crashes,
        coalesce(sum(f.involves_cyclist), 0) as cyclist_crashes
    from {{ ref('fct_traffic_crashes') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
),
sfpd as (
    select
        f.incident_date as metric_date,
        coalesce(g.block_cnn, -1) as block_cnn_key,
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
        coalesce(g.block_cnn, -1) as block_cnn_key,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
        f.tenant_id as tenant_id,
        count(*) as cases_311_opened,
        coalesce(sum(f.is_closed), 0) as cases_311_closed,
        coalesce(sum(coalesce(f.resolution_hours, 0.0)), 0.0) as sum_resolution_hours,
        count(f.resolution_hours) as cnt_resolved_with_hours
    from {{ ref('fct_311_cases') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
),
fire as (
    select
        f.call_date as metric_date,
        coalesce(g.block_cnn, -1) as block_cnn_key,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
        f.tenant_id as tenant_id,
        count(*) as fire_ems_dispatches,
        coalesce(sum(coalesce(f.response_time_seconds, 0)), 0) as sum_response_seconds,
        count(f.response_time_seconds) as cnt_response_timed
    from {{ ref('fct_fire_ems_calls') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3, 4, 5
),
exp_keys as (
    select metric_date, block_cnn_key, neighborhood_name, precinct_name, tenant_id from crashes
    union distinct
    select metric_date, block_cnn_key, neighborhood_name, precinct_name, tenant_id from sfpd
    union distinct
    select metric_date, block_cnn_key, neighborhood_name, precinct_name, tenant_id from cases311
    union distinct
    select metric_date, block_cnn_key, neighborhood_name, precinct_name, tenant_id from fire
),
expected as (
    select
        k.metric_date as metric_date,
        k.block_cnn_key as block_cnn_key,
        k.neighborhood_name as neighborhood_name,
        k.precinct_name as precinct_name,
        k.tenant_id as tenant_id,
        coalesce(b.street_name, '__NULL__') as exp_street_name,
        cast(coalesce(b.has_bike_lane, -1) as bigint) as exp_has_bike_lane,
        coalesce(w.weather_regime, '__NULL__') as exp_weather_regime,
        cast(coalesce(w.is_rainy_day, -1) as bigint) as exp_is_rainy_day,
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
    from exp_keys k
    left join crashes c
        on k.metric_date = c.metric_date and k.block_cnn_key = c.block_cnn_key
       and k.neighborhood_name = c.neighborhood_name and k.precinct_name = c.precinct_name and k.tenant_id = c.tenant_id
    left join sfpd s
        on k.metric_date = s.metric_date and k.block_cnn_key = s.block_cnn_key
       and k.neighborhood_name = s.neighborhood_name and k.precinct_name = s.precinct_name and k.tenant_id = s.tenant_id
    left join cases311 c3
        on k.metric_date = c3.metric_date and k.block_cnn_key = c3.block_cnn_key
       and k.neighborhood_name = c3.neighborhood_name and k.precinct_name = c3.precinct_name and k.tenant_id = c3.tenant_id
    left join fire f
        on k.metric_date = f.metric_date and k.block_cnn_key = f.block_cnn_key
       and k.neighborhood_name = f.neighborhood_name and k.precinct_name = f.precinct_name and k.tenant_id = f.tenant_id
    left join {{ ref('dim_street_blocks') }} b
        on k.block_cnn_key = b.block_cnn
    left join {{ ref('dim_weather_daily') }} w
        on k.metric_date = w.weather_date
),
mart as (
    select
        metric_date,
        coalesce(block_cnn, -1) as block_cnn_key,
        neighborhood_name,
        precinct_name,
        tenant_id,
        count(*) as row_cnt,
        min(coalesce(street_name, '__NULL__')) as min_street_name,
        max(coalesce(street_name, '__NULL__')) as max_street_name,
        min(cast(coalesce(has_bike_lane, -1) as bigint)) as min_has_bike_lane,
        max(cast(coalesce(has_bike_lane, -1) as bigint)) as max_has_bike_lane,
        min(coalesce(weather_regime, '__NULL__')) as min_weather_regime,
        max(coalesce(weather_regime, '__NULL__')) as max_weather_regime,
        min(cast(coalesce(is_rainy_day, -1) as bigint)) as min_is_rainy_day,
        max(cast(coalesce(is_rainy_day, -1) as bigint)) as max_is_rainy_day,
        coalesce(sum(crash_count), 0) as crash_count,
        coalesce(sum(injuries_total), 0) as injuries_total,
        coalesce(sum(fatalities_total), 0) as fatalities_total,
        coalesce(sum(pedestrian_crashes), 0) as pedestrian_crashes,
        coalesce(sum(cyclist_crashes), 0) as cyclist_crashes,
        coalesce(sum(sfpd_incident_count), 0) as sfpd_incident_count,
        coalesce(sum(cases_311_opened), 0) as cases_311_opened,
        coalesce(sum(cases_311_closed), 0) as cases_311_closed,
        coalesce(sum(sum_resolution_hours), 0.0) as sum_resolution_hours,
        coalesce(sum(cnt_resolved_with_hours), 0) as cnt_resolved_with_hours,
        coalesce(sum(fire_ems_dispatches), 0) as fire_ems_dispatches,
        coalesce(sum(sum_response_seconds), 0) as sum_response_seconds,
        coalesce(sum(cnt_response_timed), 0) as cnt_response_timed
    from {{ ref('legacy_mart_block_safety_daily') }}
    group by 1, 2, 3, 4, 5
)
select
    'missing_or_mismatched_in_mart' as failure_kind,
    e.metric_date, e.block_cnn_key, e.neighborhood_name, e.precinct_name, e.tenant_id
from expected e
left join mart m
    on e.metric_date = m.metric_date and e.block_cnn_key = m.block_cnn_key
   and e.neighborhood_name = m.neighborhood_name and e.precinct_name = m.precinct_name and e.tenant_id = m.tenant_id
where m.metric_date is null
   or m.row_cnt != 1
   or m.min_street_name != e.exp_street_name
   or m.max_street_name != e.exp_street_name
   or m.min_has_bike_lane != e.exp_has_bike_lane
   or m.max_has_bike_lane != e.exp_has_bike_lane
   or m.min_weather_regime != e.exp_weather_regime
   or m.max_weather_regime != e.exp_weather_regime
   or m.min_is_rainy_day != e.exp_is_rainy_day
   or m.max_is_rainy_day != e.exp_is_rainy_day
   or m.crash_count != e.crash_count
   or m.injuries_total != e.injuries_total
   or m.fatalities_total != e.fatalities_total
   or m.pedestrian_crashes != e.pedestrian_crashes
   or m.cyclist_crashes != e.cyclist_crashes
   or m.sfpd_incident_count != e.sfpd_incident_count
   or m.cases_311_opened != e.cases_311_opened
   or m.cases_311_closed != e.cases_311_closed
   or abs(m.sum_resolution_hours - e.sum_resolution_hours) > 1e-6
   or m.cnt_resolved_with_hours != e.cnt_resolved_with_hours
   or m.fire_ems_dispatches != e.fire_ems_dispatches
   or m.sum_response_seconds != e.sum_response_seconds
   or m.cnt_response_timed != e.cnt_response_timed
union all
select
    'extra_key_in_mart' as failure_kind,
    m.metric_date, m.block_cnn_key, m.neighborhood_name, m.precinct_name, m.tenant_id
from mart m
left join expected e
    on m.metric_date = e.metric_date and m.block_cnn_key = e.block_cnn_key
   and m.neighborhood_name = e.neighborhood_name and m.precinct_name = e.precinct_name and m.tenant_id = e.tenant_id
where e.metric_date is null
