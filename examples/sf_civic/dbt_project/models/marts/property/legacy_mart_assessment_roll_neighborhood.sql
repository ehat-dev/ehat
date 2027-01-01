{{ config(materialized='table', schema='sf_civic_marts') }}

-- Analyst-style wide table: one row per roll year, neighborhood, use category and tenant.
-- Values are stocks: never add them across roll years.
select
    f.closed_roll_year as closed_roll_year,
    {{ to_dt("concat(" ~ to_str('f.closed_roll_year') ~ ", '-01-01')") }} as roll_year_start,
    coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name,
    coalesce(pc.use_definition, 'Unknown') as use_definition,
    f.tenant_id as tenant_id,
    count(*) as parcel_count,
    sum(f.number_of_units) as housing_units,
    sum(f.assessed_total_usd) as assessed_total_usd,
    sum(f.is_implied_turnover) as implied_turnover_parcels,
    {{ cast_dbl('sum(f.is_implied_turnover)') }} / {{ cast_dbl('count(*)') }} as implied_turnover_rate,
    sum(f.has_prior_value) as comparable_parcels,
    sum(f.is_reassessed_above_cap) as reassessed_above_cap_parcels
from {{ ref('fct_property_tax_rolls') }} f
left join {{ ref('dim_geo_hierarchy') }} g
    on f.geo_id = g.geo_id
left join {{ ref('dim_neighborhoods') }} nh
    on g.neighborhood_id = nh.neighborhood_id
left join {{ ref('dim_property_class') }} pc
    on f.property_class_code = pc.property_class_code
group by 1, 2, 3, 4, 5
