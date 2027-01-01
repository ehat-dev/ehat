{{ config(materialized='table') }}

-- Deliberate overlapping SCD Type 2 conformance trap fixture (`biz_001` has overlapping windows
-- 2025-01-01..2025-02-20 and 2025-02-10..NULL, causing a 2x join fanout on 2025-02-15).
-- Used to verify that overlapping history rows are detected without corrupting the
-- clean `dim_conformance_scd2` dimension.
select
    'overlap_biz_001_v1' as scd2_row_id,
    'biz_001' as biz_key,
    'tier_standard' as risk_tier,
    'retail' as sector_code,
    'tenant_sf_central' as tenant_id,
    {{ to_dt("'2025-01-01'") }} as valid_from_date,
    {{ to_dt("'2025-02-20'") }} as valid_to_date
union all
select
    'overlap_biz_001_v2' as scd2_row_id,
    'biz_001' as biz_key,
    'tier_high' as risk_tier,
    'retail' as sector_code,
    'tenant_sf_central' as tenant_id,
    {{ to_dt("'2025-02-10'") }} as valid_from_date,
    {{ null_dt() }} as valid_to_date
