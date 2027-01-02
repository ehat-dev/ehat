{{ config(materialized='table', schema='sf_civic_marts') }}

-- Month x neighborhood x tenant roll-up of the enforcement facts. Parking figures are sample totals. Camera figures add up
-- the published camera days: 0 means the cameras reported none, null means no camera reported.
with events as (
    select {{ trunc_month('issued_date') }} as activity_month, geo_id, tenant_id,
           1 as parking_citations_sampled, fine_amount_usd as parking_fines_usd_sampled,
           0 as dbi_inspections, 0 as dbi_inspections_failed, 0 as dbi_complaints, 0 as dbi_complaints_with_notice,
           0 as health_inspections, 0 as health_closures,
           {{ null_int() }} as speed_camera_warnings, {{ null_int() }} as speed_camera_citations
    from {{ ref('fct_parking_citations') }}
    union all
    select {{ trunc_month('appointment_date') }}, geo_id, tenant_id,
           0, {{ dec_zero(18, 2) }}, is_site_visit, case when is_site_visit = 1 then is_failed else 0 end, 0, 0, 0, 0,
           {{ null_int() }}, {{ null_int() }}
    from {{ ref('fct_building_inspections') }}
    union all
    select {{ trunc_month('date_filed') }}, geo_id, tenant_id,
           0, {{ dec_zero(18, 2) }}, 0, 0, 1, has_violation_notice, 0, 0, {{ null_int() }}, {{ null_int() }}
    from {{ ref('fct_dbi_complaints') }}
    union all
    select {{ trunc_month('inspection_date') }}, geo_id, tenant_id,
           0, {{ dec_zero(18, 2) }}, 0, 0, 0, 0, 1, is_closure, {{ null_int() }}, {{ null_int() }}
    from {{ ref('fct_health_inspections') }}
    union all
    select {{ trunc_month('enforcement_date') }}, geo_id, tenant_id,
           0, {{ dec_zero(18, 2) }}, 0, 0, 0, 0, 0, 0, warnings_issued, citations_issued
    from {{ ref('fct_speed_camera_daily') }}
)

select
    e.activity_month as activity_month,
    coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name,
    e.tenant_id as tenant_id,
    sum(e.parking_citations_sampled) as parking_citations_sampled,
    sum(e.parking_fines_usd_sampled) as parking_fines_usd_sampled,
    sum(e.dbi_inspections) as dbi_inspections,
    sum(e.dbi_inspections_failed) as dbi_inspections_failed,
    sum(e.dbi_complaints) as dbi_complaints,
    sum(e.dbi_complaints_with_notice) as dbi_complaints_with_notice,
    sum(e.health_inspections) as health_inspections,
    sum(e.health_closures) as health_closures,
    sum(e.speed_camera_warnings) as speed_camera_warnings,
    sum(e.speed_camera_citations) as speed_camera_citations
from events e
left join {{ ref('dim_geo_hierarchy') }} g
    on e.geo_id = g.geo_id
left join {{ ref('dim_neighborhoods') }} nh
    on g.neighborhood_id = nh.neighborhood_id
group by 1, 2, 3
