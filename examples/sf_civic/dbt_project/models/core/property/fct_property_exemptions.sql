{{ config(materialized='incremental', unique_key='exemption_group_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- A homeowner exemption implies the owner lives there, so exemptions are published only for groups of five or more parcels.
-- Parcels without a neighborhood and neighborhoods under five parcels share one group per roll and tenant. If that group is
-- still under five it also takes the next smallest neighborhood, so no small group can be found by subtracting the others.
with neighborhoods as (
    select
        r.closed_roll_year as closed_roll_year,
        r.tenant_id as tenant_id,
        r.neighborhood_id as neighborhood_id,
        count(*) as parcels
    from {{ ref('int_property_tax_rolls') }} r
    group by r.closed_roll_year, r.tenant_id, r.neighborhood_id
),
ranked as (
    select
        n.closed_roll_year as closed_roll_year,
        n.tenant_id as tenant_id,
        n.neighborhood_id as neighborhood_id,
        n.parcels as parcels,
        coalesce(sum(n.parcels) over (
            partition by n.closed_roll_year, n.tenant_id
            order by case when n.neighborhood_id is null then 0 else 1 end, n.parcels, n.neighborhood_id
            rows between unbounded preceding and 1 preceding
        ), 0) as smaller_parcels
    from neighborhoods n
),
published as (
    select
        k.closed_roll_year as closed_roll_year,
        k.tenant_id as tenant_id,
        k.neighborhood_id as neighborhood_id
    from ranked k
    where k.neighborhood_id is not null
      and k.parcels >= 5
      and (k.smaller_parcels = 0 or k.smaller_parcels >= 5)
),
grouped as (
    select
        r.closed_roll_year as closed_roll_year,
        r.roll_start_date as roll_start_date,
        r.tenant_id as tenant_id,
        p.neighborhood_id as neighborhood_id,
        count(*) as parcels,
        sum(r.has_homeowner_exemption) as homeowner_parcels,
        sum(r.exemption_total_usd) as exemptions_usd,
        sum(r.net_assessed_usd) as net_usd
    from {{ ref('int_property_tax_rolls') }} r
    left join published p
        on r.closed_roll_year = p.closed_roll_year
       and r.tenant_id = p.tenant_id
       and r.neighborhood_id = p.neighborhood_id
    group by r.closed_roll_year, r.roll_start_date, r.tenant_id, p.neighborhood_id
)

select
    concat({{ to_str('g.closed_roll_year') }}, '|', g.tenant_id, '|', coalesce(g.neighborhood_id, 'combined')) as exemption_group_id,
    g.closed_roll_year as closed_roll_year,
    g.roll_start_date as roll_start_date,
    {{ bool_flag('g.neighborhood_id is null') }} as is_combined_group,
    g.parcels as parcel_count,
    g.homeowner_parcels as homeowner_exemption_parcels,
    g.exemptions_usd as exemption_total_usd,
    g.net_usd as net_assessed_usd,
    {{ geo_surrogate_id(null_int(), 'g.neighborhood_id', null_str(), null_int()) }} as geo_id,
    g.tenant_id as tenant_id,
    'ASR' as department_code
from grouped g
where g.parcels >= 5
