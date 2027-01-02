select p.project_id
from {{ ref('fct_affordable_housing_pipeline') }} p
left join (
    select project_id, sum(tier_units) as units
    from {{ ref('fct_affordable_income_tiers') }}
    group by project_id
) t
    on p.project_id = t.project_id
where coalesce(t.units, 0) <> p.affordable_units
