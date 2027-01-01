{{ config(materialized='incremental', unique_key='completion_id') }}

-- One row per building permit with completed units. No coordinates, so geography is its own neighborhood and district.
-- completion_id is the published permit number; the neutral keys of the other rows match no permit.
with permit_keys as (
    select
        r.completion_id as completion_id,
        r.parcel_number as parcel_number,
        {{ property_tenant_id('sd.tenant_id', 'nh.primary_tenant_id', null_str()) }} as tenant_id
    from {{ ref('stg_housing_production') }} r
    left join {{ ref('dim_neighborhoods') }} nh
        on r.neighborhood_name = nh.neighborhood_name
    left join {{ ref('dim_supervisor_districts') }} sd
        on r.supervisor_district_num = sd.supervisor_district_num
),
{{ permit_links('permit_keys', 'completion_id', 'parcel_number') }}

select
    r.completion_id as completion_id,
    pl.permit_record_id as permit_record_id,
    r.parcel_number as parcel_number,
    {{ bool_flag('tr.parcel_number is not null') }} as is_on_tax_roll,
    r.permit_type as permit_type,
    r.authorization_date as authorization_date,
    r.issued_date as issued_date,
    r.first_completion_date as first_completion_date,
    r.completion_date as completion_date,
    {{ property_year('r.completion_date') }}
        + case when extract(month from r.completion_date) >= 7 then 1 else 0 end as completion_fiscal_year,
    case when r.issued_date <= r.first_completion_date
        then {{ cast_dbl(diff_seconds('r.issued_date', 'r.first_completion_date')) }} / 86400 end as days_issue_to_completion,
    r.net_units as net_units,
    r.net_units_completed as net_units_completed,
    r.affordable_units as affordable_units,
    r.market_rate_units as market_rate_units,
    r.adu_units as adu_units,
    r.is_affordable_estimate as is_affordable_estimate,
    r.affordability_type as affordability_type,
    {{ null_int() }} as block_cnn,
    nh.neighborhood_id as neighborhood_id,
    nh.primary_precinct_id as precinct_id,
    r.supervisor_district_num as supervisor_district_num,
    {{ geo_surrogate_id(null_int(), 'nh.neighborhood_id', 'nh.primary_precinct_id', 'r.supervisor_district_num') }} as geo_id,
    {{ property_tenant_id('sd.tenant_id', 'nh.primary_tenant_id', null_str()) }} as tenant_id
from {{ ref('stg_housing_production') }} r
left join {{ ref('dim_neighborhoods') }} nh
    on r.neighborhood_name = nh.neighborhood_name
left join {{ ref('dim_supervisor_districts') }} sd
    on r.supervisor_district_num = sd.supervisor_district_num
left join (
    select distinct parcel_number, tenant_id from {{ ref('int_property_tax_rolls') }}
) tr
    on r.parcel_number = tr.parcel_number
   and {{ property_tenant_id('sd.tenant_id', 'nh.primary_tenant_id', null_str()) }} = tr.tenant_id
left join permit_links pl
    on r.completion_id = pl.permit_number
   and {{ property_tenant_id('sd.tenant_id', 'nh.primary_tenant_id', null_str()) }} = pl.tenant_id
   and coalesce(r.parcel_number, '') = pl.parcel_key
