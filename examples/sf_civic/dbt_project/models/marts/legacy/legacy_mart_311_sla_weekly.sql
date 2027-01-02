{{ config(materialized='table') }}

-- Legacy Mart #3 (Tests cross-month weeks, calendar-bounded 4-week rolling opens & real late-closing 311 updates):
-- Weekly SF 311 SLA performance by neighborhood, precinct & tenant.
with weekly as (
    select
        {{ trunc_week('f.opened_date') }} as metric_week,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(pr.precinct_name, 'UNKNOWN') as precinct_name,
        f.tenant_id as tenant_id,
        count(*) as cases_opened,
        sum(f.is_closed) as cases_closed,
        sum(coalesce(f.resolution_hours, 0.0)) as total_resolution_hours,
        count(f.resolution_hours) as resolved_count
    from {{ ref('fct_311_cases') }} f
    left join {{ ref('dim_geo_hierarchy') }} g
        on f.geo_id = g.geo_id
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_id = nh.neighborhood_id
    left join {{ ref('dim_police_precincts') }} pr
        on g.precinct_id = pr.precinct_id
    group by 1, 2, 3, 4
),
rolling_4w as (
    select
        w1.metric_week as metric_week,
        w1.neighborhood_name as neighborhood_name,
        w1.precinct_name as precinct_name,
        w1.tenant_id as tenant_id,
        sum(w2.cases_opened) as rolling_4w_cases_opened
    from weekly w1
    inner join weekly w2
        on w1.neighborhood_name = w2.neighborhood_name
       and w1.precinct_name = w2.precinct_name
       and w1.tenant_id = w2.tenant_id
       and w2.metric_week >= {{ add_days('w1.metric_week', -21) }}
       and w2.metric_week <= w1.metric_week
    group by 1, 2, 3, 4
)

select
    w.metric_week as metric_week,
    w.neighborhood_name as neighborhood_name,
    w.precinct_name as precinct_name,
    w.tenant_id as tenant_id,
    w.cases_opened as cases_opened,
    w.cases_closed as cases_closed,
    case
        when w.cases_opened > 0 then {{ cast_dbl('w.cases_closed') }} / {{ cast_dbl('w.cases_opened') }}
        else null
    end as closure_rate,
    case
        when w.resolved_count > 0 then w.total_resolution_hours / {{ cast_dbl('w.resolved_count') }}
        else null
    end as avg_resolution_hours,
    r.rolling_4w_cases_opened as rolling_4w_cases_opened
from weekly w
inner join rolling_4w r
    on w.metric_week = r.metric_week
   and w.neighborhood_name = r.neighborhood_name
   and w.precinct_name = r.precinct_name
   and w.tenant_id = r.tenant_id
