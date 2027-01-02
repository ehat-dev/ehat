{{ config(materialized='incremental', unique_key='roll_row_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Exemption fields, the exemption code and net value each show who claims a homeowner exemption. They are published only by
-- group, in fct_property_exemptions.
select
    roll_row_id,
    closed_roll_year,
    fiscal_year,
    roll_start_date,
    is_latest_roll,
    parcel_number,
    block,
    lot,
    use_code,
    property_class_code,
    year_built,
    number_of_units,
    property_area_sqft,
    lot_area_sqft,
    zoning_code,
    assessed_land_usd,
    assessed_improvement_usd,
    assessed_fixtures_usd,
    assessed_personal_property_usd,
    land_improvement_usd,
    assessed_total_usd,
    positive_land_improvement_usd,
    area_covered_value_usd,
    is_timeshare,
    last_transfer_date,
    is_implied_turnover,
    has_prior_value,
    is_reassessed_above_cap,
    address_count,
    permits_filed_count,
    geo_id,
    tenant_id,
    'ASR' as department_code
from {{ ref('int_property_tax_rolls') }}
