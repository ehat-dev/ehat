{{ config(materialized='table', schema='sf_civic_marts') }}

select
    {{ trunc_month('p.permit_start_date') }} as report_month,
    n.neighborhood_name as neighborhood_name,
    p.tenant_id as tenant_id,
    p.permit_category as permit_category,
    count(distinct case when p.is_approved = 1 then p.permit_number end) as permits_started,
    sum(p.is_approved) as permit_blocks_started,
    sum(p.is_dropped) as dropped_permit_blocks,
    sum(1 - p.is_approved - p.is_dropped) as unapproved_permit_blocks,
    sum(case when p.is_approved = 1 then coalesce(p.duration_days, 0) else 0 end) as permit_block_days_scheduled,
    sum(case when p.is_approved = 1 and p.duration_days is not null then 1 else 0 end) as permit_blocks_with_duration
from {{ ref('fct_street_use_permits') }} p
left join {{ ref('dim_geo_hierarchy') }} g
    on p.geo_id = g.geo_id
left join {{ ref('dim_neighborhoods') }} n
    on g.neighborhood_id = n.neighborhood_id
group by {{ trunc_month('p.permit_start_date') }}, n.neighborhood_name, p.tenant_id, p.permit_category
