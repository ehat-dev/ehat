{{ config(materialized='incremental', unique_key='roll_row_id') }}

-- One row per parcel per roll year. The roll carries no coordinates, so geography is its own neighborhood and district.
with roll as (
    select * from {{ ref('stg_property_tax_rolls') }}
),
latest as (
    select max(closed_roll_year) as latest_roll_year from roll
),
resolved as (
    select
        r.roll_row_id as roll_row_id,
        r.closed_roll_year as closed_roll_year,
        r.parcel_number as parcel_number,
        r.block as block,
        r.lot as lot,
        r.use_code as use_code,
        r.use_definition as use_definition,
        r.property_class_code as property_class_code,
        r.property_class_desc as property_class_desc,
        r.year_built as year_built,
        {# Values above 3000 are data-entry errors (one parcel reports 50,000) #}
        case when r.number_of_units > 3000 then null else r.number_of_units end as number_of_units,
        nullif(r.property_area_sqft, 0) as property_area_sqft,
        nullif(r.lot_area_sqft, 0) as lot_area_sqft,
        r.zoning_code as zoning_code,
        r.exemption_code as exemption_code,
        coalesce(r.homeowner_exemption_usd, {{ dec_zero() }}) as homeowner_exemption_usd,
        coalesce(r.misc_exemption_usd, {{ dec_zero() }}) as misc_exemption_usd,
        r.last_transfer_date as last_transfer_date,
        coalesce(r.assessed_land_usd, {{ dec_zero() }}) as assessed_land_usd,
        coalesce(r.assessed_improvement_usd, {{ dec_zero() }}) as assessed_improvement_usd,
        coalesce(r.assessed_fixtures_usd, {{ dec_zero() }}) as assessed_fixtures_usd,
        coalesce(r.assessed_personal_property_usd, {{ dec_zero() }}) as assessed_personal_property_usd,
        nh.neighborhood_id as neighborhood_id,
        nh.primary_precinct_id as precinct_id,
        r.supervisor_district_num as supervisor_district_num,
        {{ property_tenant_id('sd.tenant_id', 'nh.primary_tenant_id', null_str()) }} as tenant_id
    from roll r
    left join {{ ref('dim_neighborhoods') }} nh
        on r.neighborhood_name = nh.neighborhood_name
    left join {{ ref('dim_supervisor_districts') }} sd
        on r.supervisor_district_num = sd.supervisor_district_num
),
-- The prior value comes from the same tenant only, so a row never reflects a record its reader cannot see.
with_prior as (
    select
        r.*,
        p.assessed_land_usd + p.assessed_improvement_usd as prior_land_improvement_usd
    from resolved r
    left join (
        select
            parcel_number,
            tenant_id,
            closed_roll_year + 1 as next_roll_year,
            assessed_land_usd,
            assessed_improvement_usd
        from resolved
    ) p
        on r.parcel_number = p.parcel_number
       and r.tenant_id = p.tenant_id
       and r.closed_roll_year = p.next_roll_year
),
-- Counted per parcel and tenant before the join, so a parcel keeps one row and never counts another tenant's records.
parcel_addresses as (
    select
        {{ parcel_normalize('a.parcel_number') }} as parcel_number,
        tenant_id,
        count(*) as address_count
    from {{ ref('dim_addresses') }} a
    where a.parcel_number is not null
    group by {{ parcel_normalize('a.parcel_number') }}, tenant_id
),
-- Count the canonical, deduplicated filing records. Rejoining the raw permit history here
-- could restore a superseded lot or an unpadded block that does not match the parcel entity.
parcel_permits as (
    select
        parcel_number,
        tenant_id,
        count(distinct permit_number) as permit_count
    from {{ ref('int_building_permits') }}
    where parcel_number is not null and parcel_number not like '0000%'
    group by parcel_number, tenant_id
)

select
    w.roll_row_id as roll_row_id,
    w.closed_roll_year as closed_roll_year,
    {# Named for the calendar year it ends in, matching dim_time_spine.fiscal_year #}
    w.closed_roll_year + 1 as fiscal_year,
    {{ to_dt("concat(" ~ to_str('w.closed_roll_year') ~ ", '-07-01')") }} as roll_start_date,
    {{ bool_flag('w.closed_roll_year = l.latest_roll_year') }} as is_latest_roll,
    w.parcel_number as parcel_number,
    w.block as block,
    w.lot as lot,
    w.use_code as use_code,
    w.use_definition as use_definition,
    w.property_class_code as property_class_code,
    w.property_class_desc as property_class_desc,
    w.year_built as year_built,
    w.number_of_units as number_of_units,
    w.property_area_sqft as property_area_sqft,
    w.lot_area_sqft as lot_area_sqft,
    w.zoning_code as zoning_code,
    w.exemption_code as exemption_code,
    w.assessed_land_usd as assessed_land_usd,
    w.assessed_improvement_usd as assessed_improvement_usd,
    w.assessed_fixtures_usd as assessed_fixtures_usd,
    w.assessed_personal_property_usd as assessed_personal_property_usd,
    w.assessed_land_usd + w.assessed_improvement_usd as land_improvement_usd,
    w.assessed_land_usd + w.assessed_improvement_usd + w.assessed_fixtures_usd + w.assessed_personal_property_usd as assessed_total_usd,
    w.homeowner_exemption_usd as homeowner_exemption_usd,
    w.misc_exemption_usd as misc_exemption_usd,
    w.homeowner_exemption_usd + w.misc_exemption_usd as exemption_total_usd,
    w.assessed_land_usd + w.assessed_improvement_usd + w.assessed_fixtures_usd + w.assessed_personal_property_usd
        - w.homeowner_exemption_usd - w.misc_exemption_usd as net_assessed_usd,
    {# Exempt and state-assessed parcels carry zero and are left out of value distributions #}
    case when w.assessed_land_usd + w.assessed_improvement_usd > 0
        then {{ cast_dbl('w.assessed_land_usd + w.assessed_improvement_usd') }} end as positive_land_improvement_usd,
    case when w.property_area_sqft > 0 and w.assessed_land_usd + w.assessed_improvement_usd > 0
        then w.assessed_land_usd + w.assessed_improvement_usd end as area_covered_value_usd,
    {{ bool_flag('w.homeowner_exemption_usd > 0') }} as has_homeowner_exemption,
    {{ bool_flag("coalesce(w.property_class_desc, '') = 'Timeshare'") }} as is_timeshare,
    w.last_transfer_date as last_transfer_date,
    {{ bool_flag('coalesce(' ~ property_year('w.last_transfer_date') ~ ' = w.closed_roll_year - 1, false)') }} as is_implied_turnover,
    {{ bool_flag('coalesce(w.prior_land_improvement_usd > 0, false)') }} as has_prior_value,
    {# More than 2.01% above the prior roll, compared in exact decimals #}
    {{ bool_flag('coalesce(w.prior_land_improvement_usd > 0 and (w.assessed_land_usd + w.assessed_improvement_usd) * 10000 > w.prior_land_improvement_usd * 10201, false)') }} as is_reassessed_above_cap,
    coalesce(pa.address_count, 0) as address_count,
    coalesce(pp.permit_count, 0) as permits_filed_count,
    {{ null_int() }} as block_cnn,
    w.neighborhood_id as neighborhood_id,
    w.precinct_id as precinct_id,
    w.supervisor_district_num as supervisor_district_num,
    {{ geo_surrogate_id(null_int(), 'w.neighborhood_id', 'w.precinct_id', 'w.supervisor_district_num') }} as geo_id,
    w.tenant_id as tenant_id
from with_prior w
cross join latest l
left join parcel_addresses pa
    on w.parcel_number = pa.parcel_number
   and w.tenant_id = pa.tenant_id
left join parcel_permits pp
    on w.parcel_number = pp.parcel_number
   and w.tenant_id = pp.tenant_id
