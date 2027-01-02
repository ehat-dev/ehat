-- Recounts every group from the permit table on the calendar of the preset metadata. A group that has expired must
-- still have a row with 0 on each later day, for every tenant.
with bounds as (
    select
        {{ to_dt('window_start') }} as first_day,
        case
            when {{ to_dt('as_of_date') }} < {{ to_dt('window_end') }} then {{ to_dt('as_of_date') }}
            else {{ to_dt('window_end') }}
        end as last_day
    from sf_civic_raw._sf_civic_preset_meta
),
calendar as (
    select d.date_day as date_day
    from {{ ref('dim_time_spine') }} d
    cross join bounds b
    where d.date_day >= b.first_day
      and d.date_day <= b.last_day
),
permits as (
    select
        p.permit_start_date as permit_start_date,
        case when p.is_end_date_after_as_of = 1 then b.last_day else p.permit_end_date end as active_until,
        p.permit_category as permit_category,
        coalesce(g.neighborhood_id, '') as neighborhood_id,
        p.tenant_id as tenant_id
    from {{ ref('fct_street_use_permits') }} p
    cross join bounds b
    left join {{ ref('dim_geo_hierarchy') }} g
        on p.geo_id = g.geo_id
    where p.is_approved = 1
      and (p.is_end_date_after_as_of = 1 or p.permit_end_date >= p.permit_start_date)
),
changes as (
    select permit_category, neighborhood_id, tenant_id, permit_start_date as change_day, 1 as delta from permits
    union all
    select permit_category, neighborhood_id, tenant_id, {{ add_days('active_until', 1) }} as change_day, -1 as delta from permits
),
expected as (
    select
        d.date_day as date_day,
        c.permit_category as permit_category,
        c.neighborhood_id as neighborhood_id,
        c.tenant_id as tenant_id,
        sum(case when c.change_day <= d.date_day then c.delta else 0 end) as block_count
    from calendar d
    cross join (
        select permit_category, neighborhood_id, tenant_id, change_day, sum(delta) as delta
        from changes
        group by permit_category, neighborhood_id, tenant_id, change_day
    ) c
    group by d.date_day, c.permit_category, c.neighborhood_id, c.tenant_id
),
actual as (
    select
        a.date_day as date_day,
        a.permit_category as permit_category,
        coalesce(g.neighborhood_id, '') as neighborhood_id,
        a.tenant_id as tenant_id,
        a.active_permit_block_count as block_count
    from {{ ref('fct_street_use_permit_active_daily') }} a
    left join {{ ref('dim_geo_hierarchy') }} g
        on a.geo_id = g.geo_id
)
select
    e.date_day as expected_day, a.date_day as actual_day, e.tenant_id as expected_tenant, a.tenant_id as actual_tenant,
    e.block_count as expected_count, a.block_count as actual_count
from expected e
full outer join actual a
    on e.date_day = a.date_day
   and e.permit_category = a.permit_category
   and e.neighborhood_id = a.neighborhood_id
   and e.tenant_id = a.tenant_id
where e.date_day is null
   or a.date_day is null
   or e.block_count <> a.block_count
