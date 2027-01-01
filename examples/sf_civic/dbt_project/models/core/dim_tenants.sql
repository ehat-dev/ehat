{{ config(materialized='table') }}

-- Canonical SF civic regional tenants (conformed entity for fact-level RLS & ClickHouse cache partitioning).
select 'tenant_sf_north_west' as tenant_id, 'San Francisco North & West (Districts 1-4)' as tenant_label
union all
select 'tenant_sf_central' as tenant_id, 'San Francisco Central (Districts 5, 6, 8, 9)' as tenant_label
union all
select 'tenant_sf_south' as tenant_id, 'San Francisco South (Districts 7, 10, 11)' as tenant_label
union all
select 'tenant_sf_citywide' as tenant_id, 'San Francisco Citywide / Unmapped' as tenant_label
