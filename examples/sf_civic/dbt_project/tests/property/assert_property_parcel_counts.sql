-- Joining addresses and permits must not change the roll, and each count must equal a recount without the join.
-- With --as-of before the first roll everything is 0.
select check_name, expected, actual
from (
    select 'roll rows' as check_name,
        (select {{ cast_dbl('count(*)') }} from {{ ref('stg_property_tax_rolls') }}) as expected,
        (select {{ cast_dbl('count(*)') }} from {{ ref('fct_property_tax_rolls') }}) as actual
    union all
    select 'assessed total',
        (select {{ cast_dbl('coalesce(sum(coalesce(assessed_land_usd, 0) + coalesce(assessed_improvement_usd, 0) + coalesce(assessed_fixtures_usd, 0) + coalesce(assessed_personal_property_usd, 0)), 0)') }} from {{ ref('stg_property_tax_rolls') }}),
        (select {{ cast_dbl('coalesce(sum(assessed_total_usd), 0)') }} from {{ ref('fct_property_tax_rolls') }})
    union all
    select 'addresses on the latest roll',
        (select {{ cast_dbl('count(distinct eas_address_id)') }} from {{ ref('dim_addresses') }}
         where concat(upper(replace(parcel_number, '-', '')), '|', tenant_id) in (select concat(parcel_number, '|', tenant_id) from {{ ref('fct_property_tax_rolls') }} where is_latest_roll = 1)),
        (select {{ cast_dbl('coalesce(sum(address_count), 0)') }} from {{ ref('fct_property_tax_rolls') }} where is_latest_roll = 1)
    union all
    select 'permits on the latest roll',
        (select {{ cast_dbl("count(distinct concat(p.permit_number, '|', p.parcel_number, '|', p.tenant_id))") }}
         from {{ ref('fct_building_permits') }} p
         where p.permit_number is not null and p.parcel_number not like '0000%'
           and concat(p.parcel_number, '|', p.tenant_id) in (
               select concat(parcel_number, '|', tenant_id) from {{ ref('fct_property_tax_rolls') }} where is_latest_roll = 1
           )),
        (select {{ cast_dbl('coalesce(sum(permits_filed_count), 0)') }} from {{ ref('fct_property_tax_rolls') }} where is_latest_roll = 1)
) c
where expected <> actual
