{{ config(materialized='table') }}

-- Domain Legacy Mart (Transit & Mobility -> `sf_civic_marts_mobility`):
-- Weekly street-block curbside revenue, Bay Wheels bike-share demand, parking meter inventory,
-- and Muni stop density uniting `fct_parking_transactions`, `dim_parking_meters`, `fct_bike_trips`,
-- `dim_muni_stops`, and `dim_street_blocks`.
-- Migrates to native MetricFlow export `sf_civic_exports.mf_export_curbside_transit_block_weekly`.
with geo as (
    select
        g.geo_id as geo_id,
        g.block_cnn as block_cnn,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name
    from {{ ref('dim_geo_hierarchy') }} g
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_id = nh.neighborhood_id
),
parking as (
    select
        {{ trunc_week('f.session_date') }} as metric_week,
        g.block_cnn as block_cnn,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        f.tenant_id as tenant_id,
        count(*) as parking_transactions,
        sum(f.gross_paid_usd) as parking_revenue_usd,
        sum(coalesce(f.paid_minutes, 0.0)) as parking_paid_minutes_sum,
        count(distinct case when pm.active_meter_flag = 'M' then pm.post_id else null end) as active_meter_count
    from {{ ref('fct_parking_transactions') }} f
    left join geo g
        on f.geo_id = g.geo_id
    left join {{ ref('dim_parking_meters') }} pm
        on f.post_id = pm.post_id
    group by 1, 2, 3, 4
),
bikes as (
    select
        {{ trunc_week('f.trip_date') }} as metric_week,
        g.block_cnn as block_cnn,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        f.tenant_id as tenant_id,
        count(*) as bike_rides,
        sum(f.is_electric_bike) as electric_bike_rides,
        sum(f.is_member_ride) as member_bike_rides,
        sum(coalesce(f.duration_seconds, 0)) as bike_duration_seconds_sum
    from {{ ref('fct_bike_trips') }} f
    left join geo g
        on f.start_geo_id = g.geo_id
    group by 1, 2, 3, 4
),
muni_by_block as (
    select
        g.block_cnn as block_cnn,
        count(*) as muni_stop_count
    from {{ ref('dim_muni_stops') }} ms
    inner join {{ ref('dim_geo_hierarchy') }} g
        on ms.geo_id = g.geo_id
    where g.block_cnn is not null
    group by 1
),
keys as (
    select metric_week, block_cnn, neighborhood_name, tenant_id from parking
    union distinct
    select metric_week, block_cnn, neighborhood_name, tenant_id from bikes
)

select
    k.metric_week as metric_week,
    k.block_cnn as block_cnn,
    b.street_name as street_name,
    b.has_bike_lane as has_bike_lane,
    b.has_protected_bike_lane as has_protected_bike_lane,
    k.neighborhood_name as neighborhood_name,
    k.tenant_id as tenant_id,
    coalesce(m.muni_stop_count, 0) as muni_stop_count,
    coalesce(p.active_meter_count, 0) as active_meter_count,
    coalesce(p.parking_transactions, 0) as parking_transactions,
    coalesce(p.parking_revenue_usd, {{ dec_zero(18, 2) }}) as parking_revenue_usd,
    case
        when coalesce(p.parking_transactions, 0) > 0
        then {{ cast_dbl('p.parking_revenue_usd') }} / {{ cast_dbl('p.parking_transactions') }}
        else null
    end as avg_parking_revenue_per_txn,
    coalesce(p.parking_paid_minutes_sum, 0.0) as parking_paid_minutes_sum,
    coalesce(bk.bike_rides, 0) as bike_rides,
    coalesce(bk.electric_bike_rides, 0) as electric_bike_rides,
    coalesce(bk.member_bike_rides, 0) as member_bike_rides,
    case
        when coalesce(bk.bike_rides, 0) > 0
        then {{ cast_dbl('coalesce(bk.electric_bike_rides, 0)') }} / {{ cast_dbl('bk.bike_rides') }}
        else null
    end as electric_bike_share,
    coalesce(bk.bike_duration_seconds_sum, 0) as bike_duration_seconds_sum
from keys k
left join {{ ref('dim_street_blocks') }} b
    on k.block_cnn = b.block_cnn
left join muni_by_block m
    on k.block_cnn = m.block_cnn
left join parking p
    on k.metric_week = p.metric_week
   and coalesce(k.block_cnn, -1) = coalesce(p.block_cnn, -1)
   and k.neighborhood_name = p.neighborhood_name
   and k.tenant_id = p.tenant_id
left join bikes bk
    on k.metric_week = bk.metric_week
   and coalesce(k.block_cnn, -1) = coalesce(bk.block_cnn, -1)
   and k.neighborhood_name = bk.neighborhood_name
   and k.tenant_id = bk.tenant_id
