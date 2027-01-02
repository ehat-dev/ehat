-- permit_number repeats in the permit source: every row must count each visit of its own permit and tenant once, and none
-- that is assigned to another tenant.
with expected as (
    select
        f.permit_tenant_id as permit_tenant_id,
        count(i.inspection_id) as visits,
        count(case when i.result is not null then 1 end) as results
    from {{ ref('fct_permit_inspection_funnel') }} f
    left join (
        select inspection_id, permit_number, tenant_id, appointment_date, result
        from {{ ref('fct_building_inspections') }}
        where is_site_visit = 1
    ) i
        on f.permit_number = i.permit_number
       and f.tenant_id = i.tenant_id
       and f.filed_date <= i.appointment_date
    group by f.permit_tenant_id
)
select f.permit_tenant_id, e.visits, f.scheduled_visit_count, e.results, f.inspection_count
from {{ ref('fct_permit_inspection_funnel') }} f
inner join expected e on f.permit_tenant_id = e.permit_tenant_id
where f.scheduled_visit_count <> e.visits
   or f.inspection_count <> e.results
   or (f.is_inspected = 1) <> (e.results > 0)
