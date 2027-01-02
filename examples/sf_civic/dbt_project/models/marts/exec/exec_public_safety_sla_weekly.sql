{{ config(materialized='view') }}

-- Executive BI Summary #3 (`sf_civic_marts_exec.exec_public_safety_sla_weekly`):
-- Weekly police-precinct public safety SLA scorecard uniting Vision Zero crashes
-- (`legacy_mart_block_safety_daily`), Fire/EMS response SLAs (`legacy_mart_fire_ems_sla_daily`),
-- SFPD precinct incidents (`legacy_mart_sfpd_precinct_daily`), and 311 SLA (`legacy_mart_311_sla_weekly`).
-- Migrates cleanly onto `sf_civic_exports.mf_export_{block_safety_daily,fire_ems_sla_daily,sfpd_precinct_daily,311_sla_weekly}`
-- with 100% row-and-cell parity.
with crashes_weekly as (
    select
        {{ trunc_week('metric_date') }} as report_week,
        precinct_name,
        tenant_id,
        sum(crash_count) as weekly_crashes,
        sum(injuries_total) as weekly_injuries,
        sum(fatalities_total) as weekly_fatalities
    from {{ ref('legacy_mart_block_safety_daily') }}
    group by 1, 2, 3
),
fire_weekly as (
    select
        {{ trunc_week('metric_date') }} as report_week,
        precinct_name,
        tenant_id,
        sum(fire_ems_dispatches) as weekly_fire_ems_dispatches,
        sum(fire_response_seconds_total) as weekly_fire_response_seconds_total,
        sum(fire_response_timed) as weekly_fire_response_timed
    from {{ ref('legacy_mart_fire_ems_sla_daily') }}
    group by 1, 2, 3
),
sfpd_weekly as (
    select
        {{ trunc_week('metric_date') }} as report_week,
        precinct_name,
        tenant_id,
        sum(sfpd_incident_count) as weekly_sfpd_category_incidents
    from {{ ref('legacy_mart_sfpd_precinct_daily') }}
    group by 1, 2, 3
),
sla_311_weekly as (
    select
        metric_week as report_week,
        precinct_name,
        tenant_id,
        sum(cases_opened) as weekly_311_opened,
        sum(cases_closed) as weekly_311_closed
    from {{ ref('legacy_mart_311_sla_weekly') }}
    group by 1, 2, 3
),
keys as (
    select report_week, precinct_name, tenant_id from crashes_weekly
    union distinct
    select report_week, precinct_name, tenant_id from fire_weekly
    union distinct
    select report_week, precinct_name, tenant_id from sfpd_weekly
    union distinct
    select report_week, precinct_name, tenant_id from sla_311_weekly
)

select
    k.report_week as report_week,
    pr.precinct_id as precinct_id,
    k.precinct_name as precinct_name,
    k.tenant_id as tenant_id,
    coalesce(c.weekly_crashes, 0) as weekly_crashes,
    coalesce(c.weekly_injuries, 0) as weekly_injuries,
    coalesce(c.weekly_fatalities, 0) as weekly_fatalities,
    coalesce(f.weekly_fire_ems_dispatches, 0) as weekly_fire_ems_dispatches,
    case
        when coalesce(f.weekly_fire_response_timed, 0) > 0
        then {{ cast_dbl('f.weekly_fire_response_seconds_total') }} / {{ cast_dbl('f.weekly_fire_response_timed') }}
        else null
    end as weekly_avg_fire_response_seconds,
    coalesce(s.weekly_sfpd_category_incidents, 0) as weekly_sfpd_category_incidents,
    coalesce(r.weekly_311_opened, 0) as weekly_311_opened,
    coalesce(r.weekly_311_closed, 0) as weekly_311_closed,
    case
        when coalesce(r.weekly_311_opened, 0) > 0
        then {{ cast_dbl('coalesce(r.weekly_311_closed, 0)') }} / {{ cast_dbl('r.weekly_311_opened') }}
        else null
    end as weekly_311_closure_rate
from keys k
left join {{ ref('dim_police_precincts') }} pr
    on k.precinct_name = pr.precinct_name
left join crashes_weekly c
    on k.report_week = c.report_week
   and k.precinct_name = c.precinct_name
   and k.tenant_id = c.tenant_id
left join fire_weekly f
    on k.report_week = f.report_week
   and k.precinct_name = f.precinct_name
   and k.tenant_id = f.tenant_id
left join sfpd_weekly s
    on k.report_week = s.report_week
   and k.precinct_name = s.precinct_name
   and k.tenant_id = s.tenant_id
left join sla_311_weekly r
    on k.report_week = r.report_week
   and k.precinct_name = r.precinct_name
   and k.tenant_id = r.tenant_id
