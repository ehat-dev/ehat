{{ config(materialized='table') }}

-- Domain Legacy Mart (Housing & Economic Development -> `sf_civic_marts_housing_econ`):
-- Monthly neighborhood housing supply, eviction displacement, and registered business openings
-- uniting `fct_building_permits`, `fct_evictions`, and `dim_businesses_scd2`.
-- Migrates to native MetricFlow export `sf_civic_exports.mf_export_housing_displacement_monthly`.
with geo as (
    select
        g.geo_id as geo_id,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name
    from {{ ref('dim_geo_hierarchy') }} g
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_id = nh.neighborhood_id
),
permits as (
    select
        {{ trunc_month('f.filed_date') }} as metric_month,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        f.tenant_id as tenant_id,
        count(*) as permits_filed,
        sum(f.is_issued_within_30d) as permits_issued_30d,
        sum(f.effective_cost_usd) as permit_effective_cost_usd,
        sum(f.net_new_units) as net_new_housing_units
    from {{ ref('fct_building_permits') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3
),
evictions as (
    select
        {{ trunc_month('f.file_date') }} as metric_month,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        f.tenant_id as tenant_id,
        count(*) as eviction_notices,
        sum(f.is_non_payment) as non_payment_evictions,
        sum(f.is_owner_move_in) as omi_evictions,
        sum(f.is_ellis_act) as ellis_act_evictions
    from {{ ref('fct_evictions') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3
),
businesses as (
    select
        {{ trunc_month('f.source_start_date') }} as metric_month,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        f.tenant_id as tenant_id,
        count(*) as registered_businesses,
        sum(f.is_currently_active) as currently_active_businesses,
        sum(f.has_parking_tax) as parking_tax_businesses,
        sum(f.has_hotel_tax) as hotel_tax_businesses
    from {{ ref('dim_businesses_scd2') }} f
    left join geo g
        on f.geo_id = g.geo_id
    where f.source_start_date is not null
    group by 1, 2, 3
),
keys as (
    select metric_month, neighborhood_name, tenant_id from permits
    union distinct
    select metric_month, neighborhood_name, tenant_id from evictions
    union distinct
    select metric_month, neighborhood_name, tenant_id from businesses
)

select
    k.metric_month as metric_month,
    k.neighborhood_name as neighborhood_name,
    k.tenant_id as tenant_id,
    coalesce(p.permits_filed, 0) as permits_filed,
    coalesce(p.permits_issued_30d, 0) as permits_issued_30d,
    case
        when coalesce(p.permits_filed, 0) > 0
        then {{ cast_dbl('coalesce(p.permits_issued_30d, 0)') }} / {{ cast_dbl('p.permits_filed') }}
        else null
    end as permit_30d_issuance_rate,
    coalesce(p.permit_effective_cost_usd, {{ dec_zero(18, 2) }}) as permit_effective_cost_usd,
    coalesce(p.net_new_housing_units, 0) as net_new_housing_units,
    coalesce(e.eviction_notices, 0) as eviction_notices,
    coalesce(e.non_payment_evictions, 0) as non_payment_evictions,
    coalesce(e.omi_evictions, 0) as omi_evictions,
    coalesce(e.ellis_act_evictions, 0) as ellis_act_evictions,
    coalesce(b.registered_businesses, 0) as registered_businesses,
    coalesce(b.currently_active_businesses, 0) as currently_active_businesses,
    coalesce(b.parking_tax_businesses, 0) as parking_tax_businesses,
    coalesce(b.hotel_tax_businesses, 0) as hotel_tax_businesses
from keys k
left join permits p
    on k.metric_month = p.metric_month
   and k.neighborhood_name = p.neighborhood_name
   and k.tenant_id = p.tenant_id
left join evictions e
    on k.metric_month = e.metric_month
   and k.neighborhood_name = e.neighborhood_name
   and k.tenant_id = e.tenant_id
left join businesses b
    on k.metric_month = b.metric_month
   and k.neighborhood_name = b.neighborhood_name
   and k.tenant_id = b.tenant_id
