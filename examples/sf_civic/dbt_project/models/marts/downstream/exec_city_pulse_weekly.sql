{{ config(materialized='view') }}

-- Downstream executive report consuming legacy marts via ref() to prove zero-breakage migration
-- once legacy_mart_* models are replaced by stable views.
-- Pre-aggregates safety (block-day grain) and mobility (neighborhood-day grain) independently
-- to (report_week, neighborhood_name, tenant_id) before joining to avoid any fanout or dropped rows.
with safety_weekly as (
    select
        {{ trunc_week('metric_date') }} as report_week,
        neighborhood_name,
        tenant_id,
        sum(crash_count) as weekly_crashes,
        sum(injuries_total) as weekly_injuries,
        sum(sfpd_incident_count) as weekly_sfpd_incidents,
        sum(cases_311_opened) as weekly_311_cases,
        sum(fire_ems_dispatches) as weekly_fire_ems_dispatches
    from {{ ref('legacy_mart_block_safety_daily') }}
    group by 1, 2, 3
),
mobility_weekly as (
    select
        {{ trunc_week('metric_date') }} as report_week,
        neighborhood_name,
        tenant_id,
        sum(bike_ride_count) as weekly_bike_rides,
        sum(parking_revenue_usd) as weekly_parking_revenue_usd
    from {{ ref('legacy_mart_transit_mobility_daily') }}
    group by 1, 2, 3
),
keys as (
    select report_week, neighborhood_name, tenant_id from safety_weekly
    union distinct
    select report_week, neighborhood_name, tenant_id from mobility_weekly
)

select
    k.report_week as report_week,
    nh.neighborhood_id as neighborhood_id,
    k.neighborhood_name as neighborhood_name,
    k.tenant_id as tenant_id,
    coalesce(s.weekly_crashes, 0) as weekly_crashes,
    coalesce(s.weekly_injuries, 0) as weekly_injuries,
    coalesce(s.weekly_sfpd_incidents, 0) as weekly_sfpd_incidents,
    coalesce(s.weekly_311_cases, 0) as weekly_311_cases,
    coalesce(s.weekly_fire_ems_dispatches, 0) as weekly_fire_ems_dispatches,
    coalesce(m.weekly_bike_rides, 0) as weekly_bike_rides,
    coalesce(m.weekly_parking_revenue_usd, {{ dec_zero(18, 2) }}) as weekly_parking_revenue_usd
from keys k
left join {{ ref('dim_neighborhoods') }} nh
    on k.neighborhood_name = nh.neighborhood_name
left join safety_weekly s
    on k.report_week = s.report_week
   and k.neighborhood_name = s.neighborhood_name
   and k.tenant_id = s.tenant_id
left join mobility_weekly m
    on k.report_week = m.report_week
   and k.neighborhood_name = m.neighborhood_name
   and k.tenant_id = m.tenant_id
