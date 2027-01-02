-- Fails if exec_city_pulse_weekly diverges from legacy_mart_block_safety_daily / legacy_mart_transit_mobility_daily
-- at FULL grain (report_week, neighborhood_name, tenant_id):
-- checks duplicate grain keys, missing/extra keys (including tenant reassignment!), and all measures.
with safety_w as (
    select
        {{ trunc_week('metric_date') }} as report_week,
        neighborhood_name,
        tenant_id,
        coalesce(sum(crash_count), 0) as weekly_crashes,
        coalesce(sum(injuries_total), 0) as weekly_injuries,
        coalesce(sum(sfpd_incident_count), 0) as weekly_sfpd_incidents,
        coalesce(sum(cases_311_opened), 0) as weekly_311_cases,
        coalesce(sum(fire_ems_dispatches), 0) as weekly_fire_ems_dispatches
    from {{ ref('legacy_mart_block_safety_daily') }}
    group by 1, 2, 3
),
mobility_w as (
    select
        {{ trunc_week('metric_date') }} as report_week,
        neighborhood_name,
        tenant_id,
        coalesce(sum(bike_ride_count), 0) as weekly_bike_rides,
        coalesce(sum(parking_revenue_usd), {{ dec_zero(18, 2) }}) as weekly_parking_revenue_usd
    from {{ ref('legacy_mart_transit_mobility_daily') }}
    group by 1, 2, 3
),
exp_keys as (
    select report_week, neighborhood_name, tenant_id from safety_w
    union distinct
    select report_week, neighborhood_name, tenant_id from mobility_w
),
expected as (
    select
        k.report_week as report_week,
        coalesce(nh.neighborhood_id, '__NULL__') as exp_neighborhood_id,
        k.neighborhood_name as neighborhood_name,
        k.tenant_id as tenant_id,
        coalesce(s.weekly_crashes, 0) as weekly_crashes,
        coalesce(s.weekly_injuries, 0) as weekly_injuries,
        coalesce(s.weekly_sfpd_incidents, 0) as weekly_sfpd_incidents,
        coalesce(s.weekly_311_cases, 0) as weekly_311_cases,
        coalesce(s.weekly_fire_ems_dispatches, 0) as weekly_fire_ems_dispatches,
        coalesce(m.weekly_bike_rides, 0) as weekly_bike_rides,
        coalesce(m.weekly_parking_revenue_usd, {{ dec_zero(18, 2) }}) as weekly_parking_revenue_usd
    from exp_keys k
    left join {{ ref('dim_neighborhoods') }} nh
        on k.neighborhood_name = nh.neighborhood_name
    left join safety_w s
        on k.report_week = s.report_week and k.neighborhood_name = s.neighborhood_name and k.tenant_id = s.tenant_id
    left join mobility_w m
        on k.report_week = m.report_week and k.neighborhood_name = m.neighborhood_name and k.tenant_id = m.tenant_id
),
pulse as (
    select
        report_week,
        neighborhood_name,
        tenant_id,
        count(*) as row_cnt,
        min(coalesce(neighborhood_id, '__NULL__')) as min_neighborhood_id,
        max(coalesce(neighborhood_id, '__NULL__')) as max_neighborhood_id,
        coalesce(sum(weekly_crashes), 0) as weekly_crashes,
        coalesce(sum(weekly_injuries), 0) as weekly_injuries,
        coalesce(sum(weekly_sfpd_incidents), 0) as weekly_sfpd_incidents,
        coalesce(sum(weekly_311_cases), 0) as weekly_311_cases,
        coalesce(sum(weekly_fire_ems_dispatches), 0) as weekly_fire_ems_dispatches,
        coalesce(sum(weekly_bike_rides), 0) as weekly_bike_rides,
        coalesce(sum(weekly_parking_revenue_usd), {{ dec_zero(18, 2) }}) as weekly_parking_revenue_usd
    from {{ ref('exec_city_pulse_weekly') }}
    group by 1, 2, 3
)
select
    'missing_or_mismatched_in_pulse' as failure_kind,
    e.report_week, e.neighborhood_name, e.tenant_id
from expected e
left join pulse p
    on e.report_week = p.report_week and e.neighborhood_name = p.neighborhood_name and e.tenant_id = p.tenant_id
where p.report_week is null
   or p.row_cnt != 1
   or p.min_neighborhood_id != e.exp_neighborhood_id
   or p.max_neighborhood_id != e.exp_neighborhood_id
   or p.weekly_crashes != e.weekly_crashes
   or p.weekly_injuries != e.weekly_injuries
   or p.weekly_sfpd_incidents != e.weekly_sfpd_incidents
   or p.weekly_311_cases != e.weekly_311_cases
   or p.weekly_fire_ems_dispatches != e.weekly_fire_ems_dispatches
   or p.weekly_bike_rides != e.weekly_bike_rides
   or p.weekly_parking_revenue_usd != e.weekly_parking_revenue_usd
union all
select
    'extra_key_in_pulse' as failure_kind,
    p.report_week, p.neighborhood_name, p.tenant_id
from pulse p
left join expected e
    on p.report_week = e.report_week and p.neighborhood_name = e.neighborhood_name and p.tenant_id = e.tenant_id
where e.report_week is null
