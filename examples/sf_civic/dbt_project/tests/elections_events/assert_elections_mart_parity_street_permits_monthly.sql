with expected as (
    select
        t.date_month as report_month,
        coalesce(n.neighborhood_name, '') as neighborhood_name,
        p.tenant_id as tenant_id,
        p.permit_category as permit_category,
        count(distinct case when p.is_approved = 1 then p.permit_number end) as permits_started,
        sum(case when p.is_approved = 1 then 1 else 0 end) as permit_blocks_started,
        sum(case when p.is_dropped = 1 then 1 else 0 end) as dropped_permit_blocks,
        count(*) - sum(case when p.is_approved = 1 or p.is_dropped = 1 then 1 else 0 end) as unapproved_permit_blocks,
        sum(case when p.is_approved = 1 then coalesce(p.duration_days, 0) else 0 end) as permit_block_days_scheduled,
        sum(case when p.is_approved = 1 and p.duration_days is not null then 1 else 0 end) as permit_blocks_with_duration
    from {{ ref('fct_street_use_permits') }} p
    inner join {{ ref('dim_time_spine') }} t
        on p.permit_start_date = t.date_day
    left join {{ ref('dim_geo_hierarchy') }} g
        on p.geo_id = g.geo_id
    left join {{ ref('dim_neighborhoods') }} n
        on g.neighborhood_id = n.neighborhood_id
    group by t.date_month, coalesce(n.neighborhood_name, ''), p.tenant_id, p.permit_category
),
actual as (
    select
        report_month, coalesce(neighborhood_name, '') as neighborhood_name, tenant_id, permit_category,
        permits_started, permit_blocks_started, dropped_permit_blocks, unapproved_permit_blocks, permit_block_days_scheduled, permit_blocks_with_duration
    from {{ ref('legacy_mart_street_permits_monthly') }}
)
select e.report_month as expected_month, a.report_month as actual_month
from expected e
full outer join actual a
    on e.report_month = a.report_month
   and e.neighborhood_name = a.neighborhood_name
   and e.tenant_id = a.tenant_id
   and e.permit_category = a.permit_category
where e.report_month is null
   or a.report_month is null
{% for metric in ['permits_started', 'permit_blocks_started', 'dropped_permit_blocks', 'unapproved_permit_blocks',
                  'permit_block_days_scheduled', 'permit_blocks_with_duration'] %}
   or a.{{ metric }} is null or e.{{ metric }} is null or e.{{ metric }} <> a.{{ metric }}
{% endfor %}
