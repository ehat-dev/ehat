{{ config(materialized='incremental', unique_key='business_location_id') }}
-- depends_on: {{ ref('dim_geo_hierarchy') }}

-- Real SCD2 Registered Businesses dimension normalized to surrogate geo_id -> dim_geo_hierarchy
-- and tenant_id, with valid_from_date coalesced to DATE '1900-01-01' when source start date is missing.
select
    business_location_id,
    certificate_number,
    business_account_id,
    normalized_address,
    zip_code,
    latitude,
    longitude,
    geo_id,
    tenant_id,
    naics_code,
    source_start_date,
    valid_from_date,
    valid_to_date,
    has_missing_source_start_date,
    has_inverted_source_dates,
    is_currently_active,
    has_parking_tax,
    has_hotel_tax,
    is_admin_closed
from {{ ref('int_businesses_scd2') }}
