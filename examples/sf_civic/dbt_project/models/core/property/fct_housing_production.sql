{{ config(materialized='incremental', unique_key='completion_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

select
    completion_id,
    permit_record_id,
    parcel_number,
    is_on_tax_roll,
    permit_type,
    authorization_date,
    issued_date,
    first_completion_date,
    completion_date,
    completion_fiscal_year,
    days_issue_to_completion,
    net_units,
    net_units_completed,
    affordable_units,
    market_rate_units,
    adu_units,
    is_affordable_estimate,
    affordability_type,
    geo_id,
    tenant_id
from {{ ref('int_housing_production') }}
