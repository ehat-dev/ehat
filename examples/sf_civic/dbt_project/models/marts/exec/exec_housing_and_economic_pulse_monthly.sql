{{ config(materialized='view') }}

-- Executive BI Summary #2 (`sf_civic_marts_exec.exec_housing_and_economic_pulse_monthly`):
-- Monthly neighborhood pulse uniting Housing & Economic Development (`legacy_mart_housing_displacement_monthly`)
-- with Civic Operations month-end open 311 backlog (`legacy_mart_open_backlog_monthly`).
-- Migrates cleanly onto `sf_civic_exports.mf_export_housing_displacement_monthly` +
-- `sf_civic_exports.mf_export_open_backlog_monthly` with 100% row-and-cell parity.
with housing as (
    select
        metric_month as report_month,
        neighborhood_name,
        tenant_id,
        permits_filed,
        permits_issued_30d,
        permit_effective_cost_usd,
        eviction_notices,
        registered_businesses,
        currently_active_businesses
    from {{ ref('legacy_mart_housing_displacement_monthly') }}
),
backlog as (
    select
        metric_month as report_month,
        neighborhood_name,
        tenant_id,
        ending_open_311_cases
    from {{ ref('legacy_mart_open_backlog_monthly') }}
    where ending_open_311_cases > 0
),
keys as (
    select report_month, neighborhood_name, tenant_id from housing
    union distinct
    select report_month, neighborhood_name, tenant_id from backlog
)

select
    k.report_month as report_month,
    nh.neighborhood_id as neighborhood_id,
    k.neighborhood_name as neighborhood_name,
    k.tenant_id as tenant_id,
    coalesce(h.permits_filed, 0) as monthly_permits_filed,
    coalesce(h.permits_issued_30d, 0) as monthly_permits_issued_30d,
    case
        when coalesce(h.permits_filed, 0) > 0
        then {{ cast_dbl('coalesce(h.permits_issued_30d, 0)') }} / {{ cast_dbl('h.permits_filed') }}
        else null
    end as monthly_permit_30d_issuance_rate,
    coalesce(h.permit_effective_cost_usd, {{ dec_zero(18, 2) }}) as monthly_permit_effective_cost_usd,
    coalesce(h.eviction_notices, 0) as monthly_eviction_notices,
    coalesce(h.registered_businesses, 0) as monthly_registered_businesses,
    coalesce(h.currently_active_businesses, 0) as monthly_currently_active_businesses,
    coalesce(b.ending_open_311_cases, 0) as ending_open_311_cases
from keys k
left join {{ ref('dim_neighborhoods') }} nh
    on k.neighborhood_name = nh.neighborhood_name
left join housing h
    on k.report_month = h.report_month
   and k.neighborhood_name = h.neighborhood_name
   and k.tenant_id = h.tenant_id
left join backlog b
    on k.report_month = b.report_month
   and k.neighborhood_name = b.neighborhood_name
   and k.tenant_id = b.tenant_id
