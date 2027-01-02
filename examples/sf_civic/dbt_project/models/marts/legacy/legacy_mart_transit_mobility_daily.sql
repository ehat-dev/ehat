{{ config(materialized='table') }}

-- Legacy Mart #2:
-- Daily SF transit & mobility metrics joining Bay Wheels bike rides, SFMTA parking meter revenue & weather.
with geo as (
    select
        g.geo_id as geo_id,
        coalesce(nh.neighborhood_name, 'Unknown') as neighborhood_name
    from {{ ref('dim_geo_hierarchy') }} g
    left join {{ ref('dim_neighborhoods') }} nh
        on g.neighborhood_id = nh.neighborhood_id
),
bikes as (
    select
        f.trip_date as metric_date,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        f.tenant_id as tenant_id,
        count(*) as bike_ride_count,
        sum(f.is_electric_bike) as electric_bike_rides,
        sum(f.is_member_ride) as member_bike_rides,
        sum(coalesce(f.duration_seconds, 0)) as bike_duration_seconds_sum
    from {{ ref('fct_bike_trips') }} f
    left join geo g
        on f.start_geo_id = g.geo_id
    group by 1, 2, 3
),
parking as (
    select
        f.session_date as metric_date,
        coalesce(g.neighborhood_name, 'Unknown') as neighborhood_name,
        f.tenant_id as tenant_id,
        count(*) as parking_txn_count,
        sum(f.gross_paid_usd) as parking_revenue_usd,
        sum(coalesce(f.paid_minutes, 0.0)) as parking_paid_minutes_sum
    from {{ ref('fct_parking_transactions') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3
),
keys as (
    select metric_date, neighborhood_name, tenant_id from bikes
    union distinct
    select metric_date, neighborhood_name, tenant_id from parking
)

select
    k.metric_date as metric_date,
    k.neighborhood_name as neighborhood_name,
    k.tenant_id as tenant_id,
    w.weather_regime as weather_regime,
    w.is_rainy_day as is_rainy_day,
    w.precipitation_mm as precipitation_mm,
    coalesce(b.bike_ride_count, 0) as bike_ride_count,
    coalesce(b.electric_bike_rides, 0) as electric_bike_rides,
    case
        when coalesce(b.bike_ride_count, 0) > 0
        then {{ cast_dbl('coalesce(b.electric_bike_rides, 0)') }} / {{ cast_dbl('b.bike_ride_count') }}
        else null
    end as electric_bike_share,
    coalesce(b.member_bike_rides, 0) as member_bike_rides,
    coalesce(b.bike_duration_seconds_sum, 0) as bike_duration_seconds_sum,
    coalesce(p.parking_txn_count, 0) as parking_txn_count,
    coalesce(p.parking_revenue_usd, {{ dec_zero(18, 2) }}) as parking_revenue_usd,
    coalesce(p.parking_paid_minutes_sum, 0.0) as parking_paid_minutes_sum
from keys k
left join bikes b
    on k.metric_date = b.metric_date
   and k.neighborhood_name = b.neighborhood_name
   and k.tenant_id = b.tenant_id
left join parking p
    on k.metric_date = p.metric_date
   and k.neighborhood_name = p.neighborhood_name
   and k.tenant_id = p.tenant_id
left join {{ ref('dim_weather_daily') }} w
    on k.metric_date = w.weather_date
