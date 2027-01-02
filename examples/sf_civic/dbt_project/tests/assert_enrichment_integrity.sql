-- Fails if:
--   1) Valid non-inverted timestamp pairs silently produce NULL durations across facts, OR
--   2) Any of the 9 core facts has NULL weather_date on any row whose primary event date is <= max(dim_weather_daily.weather_date) when dim_weather_daily is populated (tolerates trailing NOAA publisher lag & 0-row weather-less light suites while immediately failing on any interior weather gap), OR
--   3) Geo/address block-CNN snapping (including bike destination end_block_cnn) collapses below 90% coverage.
with duration_null_checks as (
    select 'fct_bike_trips_null_duration' as check_name, count(*) as bad_cnt
    from {{ ref('fct_bike_trips') }}
    where started_ts is not null and ended_ts is not null and ended_ts >= started_ts and duration_seconds is null
    union all
    select 'fct_311_cases_null_resolution_hours' as check_name, count(*) as bad_cnt
    from {{ ref('fct_311_cases') }}
    where opened_ts is not null and closed_ts is not null and closed_ts >= opened_ts and resolution_hours is null
    union all
    select 'fct_fire_ems_null_response_time' as check_name, count(*) as bad_cnt
    from {{ ref('fct_fire_ems_calls') }}
    where received_ts is not null and on_scene_ts is not null and on_scene_ts >= received_ts and response_time_seconds is null
    union all
    select 'fct_fire_ems_null_dispatch_delay' as check_name, count(*) as bad_cnt
    from {{ ref('fct_fire_ems_calls') }}
    where received_ts is not null and dispatch_ts is not null and dispatch_ts >= received_ts and dispatch_delay_seconds is null
    union all
    select 'fct_parking_txns_null_paid_minutes' as check_name, count(*) as bad_cnt
    from {{ ref('fct_parking_transactions') }}
    where session_start_ts is not null and session_end_ts is not null and session_end_ts >= session_start_ts and paid_minutes is null
    union all
    select 'fct_sfpd_null_report_delay' as check_name, count(*) as bad_cnt
    from {{ ref('fct_sfpd_incidents') }}
    where incident_ts is not null and report_ts is not null and report_ts >= incident_ts and report_delay_hours is null
),
weather_bounds as (
    select
        cast(count(*) as bigint) as weather_cnt,
        max(weather_date) as max_weather_date
    from {{ ref('dim_weather_daily') }}
),
weather_date_null_checks as (
    select 'fct_traffic_crashes_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_traffic_crashes') }} f
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and f.collision_date <= wb.max_weather_date
      and f.weather_date is null
    union all
    select 'fct_sfpd_incidents_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_sfpd_incidents') }} f
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and f.incident_date <= wb.max_weather_date
      and f.weather_date is null
    union all
    select 'fct_311_cases_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_311_cases') }} f
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and f.opened_date <= wb.max_weather_date
      and f.weather_date is null
    union all
    select 'fct_311_open_backlog_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_311_open_backlog') }} b
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and b.snapshot_date <= wb.max_weather_date
      and b.weather_date is null
    union all
    select 'fct_fire_ems_calls_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_fire_ems_calls') }} f
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and f.call_date <= wb.max_weather_date
      and f.weather_date is null
    union all
    select 'fct_parking_transactions_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_parking_transactions') }} f
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and f.session_date <= wb.max_weather_date
      and f.weather_date is null
    union all
    select 'fct_building_permits_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_building_permits') }} f
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and f.filed_date <= wb.max_weather_date
      and f.weather_date is null
    union all
    select 'fct_evictions_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_evictions') }} f
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and f.file_date <= wb.max_weather_date
      and f.weather_date is null
    union all
    select 'fct_bike_trips_null_weather_date' as check_name, count(*) as bad_cnt
    from {{ ref('fct_bike_trips') }} f
    cross join weather_bounds wb
    where wb.weather_cnt > 0
      and f.trip_date <= wb.max_weather_date
      and f.weather_date is null
),
geo_coverage_checks as (
    select 'fct_bike_trips_low_start_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_bike_trips') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.start_geo_id = g.geo_id
    where f.start_lat between 37.70 and 37.82 and f.start_lon between -122.52 and -122.35
    union all
    select 'fct_bike_trips_low_end_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_bike_trips') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.end_geo_id = g.geo_id
    where f.end_lat between 37.70 and 37.82 and f.end_lon between -122.52 and -122.35
    union all
    select 'fct_traffic_crashes_low_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_traffic_crashes') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.geo_id = g.geo_id
    where f.latitude between 37.70 and 37.82 and f.longitude between -122.52 and -122.35
    union all
    select 'fct_sfpd_incidents_low_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_sfpd_incidents') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.geo_id = g.geo_id
    where f.latitude between 37.70 and 37.82 and f.longitude between -122.52 and -122.35
    union all
    select 'fct_311_cases_low_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_311_cases') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.geo_id = g.geo_id
    where f.latitude between 37.70 and 37.82 and f.longitude between -122.52 and -122.35
    union all
    select 'fct_fire_ems_calls_low_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_fire_ems_calls') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.geo_id = g.geo_id
    where f.latitude between 37.70 and 37.82 and f.longitude between -122.52 and -122.35
    union all
    select 'fct_building_permits_low_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_building_permits') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.geo_id = g.geo_id
    where f.latitude between 37.70 and 37.82 and f.longitude between -122.52 and -122.35
    union all
    select 'fct_evictions_low_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_evictions') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.geo_id = g.geo_id
    where f.latitude between 37.70 and 37.82 and f.longitude between -122.52 and -122.35
    union all
    select 'fct_parking_transactions_low_block_coverage' as check_name, count(*) as total_cnt, sum({{ bool_flag('g.block_cnn is not null') }}) as mapped_cnt
    from {{ ref('fct_parking_transactions') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.geo_id = g.geo_id
)
select check_name, cast(bad_cnt as bigint) as metric_val
from duration_null_checks
where bad_cnt > 0
union all
select check_name, cast(bad_cnt as bigint) as metric_val
from weather_date_null_checks
where bad_cnt > 0
union all
select check_name, cast(total_cnt as bigint) - cast(mapped_cnt as bigint) as metric_val
from geo_coverage_checks
where total_cnt > 0
  and {{ cast_dbl('mapped_cnt') }} / {{ cast_dbl('total_cnt') }} < 0.90
