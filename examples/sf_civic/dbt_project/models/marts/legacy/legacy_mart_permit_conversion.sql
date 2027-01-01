{{ config(materialized='table') }}

-- Legacy Mart #6:
-- 30-day building permit filed -> issued conversion funnel by month & neighborhood.
select
    {{ trunc_month('f.filed_date') }} as filed_month,
    coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name,
    f.tenant_id as tenant_id,
    count(*) as permits_filed,
    sum(f.is_issued) as permits_issued_ever,
    sum(f.is_issued_within_30d) as permits_issued_within_30d,
    case
        when count(*) > 0 then {{ cast_dbl('sum(f.is_issued_within_30d)') }} / {{ cast_dbl('count(*)') }}
        else null
    end as conversion_rate_30d,
    sum(f.estimated_cost_usd) as total_estimated_cost_usd,
    sum(f.effective_cost_usd) as total_effective_cost_usd,
    sum(f.net_new_units) as net_new_housing_units
from {{ ref('fct_building_permits') }} f
left join {{ ref('dim_geo_hierarchy') }} g
    on f.geo_id = g.geo_id
left join {{ ref('dim_neighborhoods') }} nh
    on g.neighborhood_id = nh.neighborhood_id
group by 1, 2, 3
