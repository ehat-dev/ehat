-- Recomputes the mart from staging at its full grain, including missing and extra keys. Only the tenant and the two
-- prior-roll flags come from the fact; packs/property.yml reconciles those flags with raw rows.
with expected as (
    select
        s.closed_roll_year as closed_roll_year,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name,
        coalesce(s.use_definition, 'Unknown') as use_definition,
        f.tenant_id as tenant_id,
        count(*) as parcel_count,
        coalesce(sum(case when s.number_of_units <= 3000 then s.number_of_units end), 0) as housing_units,
        sum(coalesce(s.assessed_land_usd, 0) + coalesce(s.assessed_improvement_usd, 0)
            + coalesce(s.assessed_fixtures_usd, 0) + coalesce(s.assessed_personal_property_usd, 0)) as assessed_total_usd,
        sum(case when {{ property_year('s.last_transfer_date') }} = s.closed_roll_year - 1 then 1 else 0 end) as implied_turnover_parcels,
        sum(f.has_prior_value) as comparable_parcels,
        sum(f.is_reassessed_above_cap) as reassessed_above_cap_parcels
    from {{ ref('stg_property_tax_rolls') }} s
    inner join {{ ref('fct_property_tax_rolls') }} f on s.roll_row_id = f.roll_row_id
    left join {{ ref('dim_neighborhoods') }} nh on s.neighborhood_name = nh.neighborhood_name
    group by 1, 2, 3, 4
)

select e.closed_roll_year, e.neighborhood_name, e.use_definition, e.tenant_id
from expected e
full outer join {{ ref('legacy_mart_assessment_roll_neighborhood') }} m
    on e.closed_roll_year = m.closed_roll_year
   and e.neighborhood_name = m.neighborhood_name
   and e.use_definition = m.use_definition
   and e.tenant_id = m.tenant_id
where e.closed_roll_year is null
   or m.closed_roll_year is null
   or e.parcel_count <> m.parcel_count
   or e.housing_units <> coalesce(m.housing_units, 0)
   or e.assessed_total_usd <> m.assessed_total_usd
   or e.implied_turnover_parcels <> m.implied_turnover_parcels
   or abs({{ cast_dbl('e.implied_turnover_parcels') }} / {{ cast_dbl('e.parcel_count') }} - coalesce(m.implied_turnover_rate, -1)) > 0.000000000001
   or m.roll_year_start is null
   or {{ property_year('m.roll_year_start') }} <> e.closed_roll_year
   or extract(month from m.roll_year_start) <> 1
   or extract(day from m.roll_year_start) <> 1
   or e.comparable_parcels <> m.comparable_parcels
   or e.reassessed_above_cap_parcels <> m.reassessed_above_cap_parcels
