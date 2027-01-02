{{ config(materialized='table') }}

-- Domain Legacy Mart (Public Safety -> `sf_civic_marts_safety`):
-- Daily Fire & EMS response-time SLA rollup at
-- `(metric_date, call_type_group, neighborhood_name, precinct_name, tenant_id)` grain
-- with decomposed avg response components, min/max latency, ALS volume, and nullable weather.
-- Migrates to native MetricFlow export `sf_civic_exports.mf_export_fire_ems_sla_daily`.
with geo as (
    select
        g.geo_id as geo_id,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(pr.precinct_name, 'UNKNOWN') as precinct_name
    from {{ ref('dim_geo_hierarchy') }} g
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_police_precincts') }} pr
        on g.precinct_id = pr.precinct_id
)

select
    f.call_date as metric_date,
    coalesce(f.call_type_group, 'Unknown') as call_type_group,
    coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
    coalesce(g.precinct_name, 'UNKNOWN') as precinct_name,
    f.tenant_id as tenant_id,
    coalesce(w.weather_regime, 'unknown') as weather_regime,
    w.is_rainy_day as is_rainy_day,
    count(*) as fire_ems_dispatches,
    sum(f.is_als_unit) as als_dispatches,
    sum(coalesce(f.dispatch_delay_seconds, 0)) as dispatch_delay_seconds_sum,
    sum(coalesce(f.response_time_seconds, 0)) as fire_response_seconds_total,
    count(f.response_time_seconds) as fire_response_timed,
    case
        when count(f.response_time_seconds) > 0
        then {{ cast_dbl('sum(f.response_time_seconds)') }} / {{ cast_dbl('count(f.response_time_seconds)') }}
        else null
    end as avg_fire_response_seconds,
    min(f.response_time_seconds) as min_fire_response_seconds,
    max(f.response_time_seconds) as max_fire_response_seconds
from {{ ref('fct_fire_ems_calls') }} f
left join geo g
    on f.geo_id = g.geo_id
left join {{ ref('dim_weather_daily') }} w
    on f.weather_date = w.weather_date
group by 1, 2, 3, 4, 5, 6, 7
