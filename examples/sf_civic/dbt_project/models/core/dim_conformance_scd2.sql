{{ config(materialized='table') }}

-- Deterministic multi-version SCD Type 2 conformance dimension keyed by natural key `biz_key`
-- with mid-Q1 2025 validity transitions (`valid_from_date` .. `valid_to_date`), enabling real
-- MetricFlow SCD2 temporal joins without
-- altering any real DataSF table.
select
    'biz_001_v1' as scd2_row_id,
    'biz_001' as biz_key,
    'tier_standard' as risk_tier,
    'retail' as sector_code,
    'tenant_sf_central' as tenant_id,
    {{ to_dt("'2025-01-01'") }} as valid_from_date,
    {{ to_dt("'2025-02-01'") }} as valid_to_date
union all
select
    'biz_001_v2' as scd2_row_id,
    'biz_001' as biz_key,
    'tier_high' as risk_tier,
    'retail' as sector_code,
    'tenant_sf_central' as tenant_id,
    {{ to_dt("'2025-02-01'") }} as valid_from_date,
    {{ null_dt() }} as valid_to_date
union all
select
    'biz_002_v1' as scd2_row_id,
    'biz_002' as biz_key,
    'tier_low' as risk_tier,
    'food_service' as sector_code,
    'tenant_sf_north_west' as tenant_id,
    {{ to_dt("'2025-01-01'") }} as valid_from_date,
    {{ to_dt("'2025-02-15'") }} as valid_to_date
union all
select
    'biz_002_v2' as scd2_row_id,
    'biz_002' as biz_key,
    'tier_standard' as risk_tier,
    'hospitality' as sector_code,
    'tenant_sf_north_west' as tenant_id,
    {{ to_dt("'2025-02-15'") }} as valid_from_date,
    {{ null_dt() }} as valid_to_date
union all
select
    'biz_003_v1' as scd2_row_id,
    'biz_003' as biz_key,
    'tier_high' as risk_tier,
    'logistics' as sector_code,
    'tenant_sf_south' as tenant_id,
    {{ to_dt("'2025-01-01'") }} as valid_from_date,
    {{ to_dt("'2025-03-01'") }} as valid_to_date
union all
select
    'biz_003_v2' as scd2_row_id,
    'biz_003' as biz_key,
    'tier_low' as risk_tier,
    'logistics' as sector_code,
    'tenant_sf_south' as tenant_id,
    {{ to_dt("'2025-03-01'") }} as valid_from_date,
    {{ null_dt() }} as valid_to_date
union all
select
    'biz_004_v1' as scd2_row_id,
    'biz_004' as biz_key,
    'tier_standard' as risk_tier,
    'civic' as sector_code,
    'tenant_sf_citywide' as tenant_id,
    {{ to_dt("'2025-01-01'") }} as valid_from_date,
    {{ null_dt() }} as valid_to_date
