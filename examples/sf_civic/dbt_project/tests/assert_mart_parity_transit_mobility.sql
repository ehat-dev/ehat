-- Fails if legacy_mart_transit_mobility_daily diverges from fct_bike_trips, fct_parking_transactions,
-- or dim_weather_daily at FULL grain (metric_date, neighborhood_name, tenant_id):
-- checks duplicate grain keys, missing/extra keys (including tenant reassignment!), ALL measures
-- (including parking_paid_minutes_sum), and weather attributes (weather_regime, is_rainy_day, precipitation_mm).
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
        coalesce(sum(f.is_electric_bike), 0) as electric_bike_rides,
        coalesce(sum(f.is_member_ride), 0) as member_bike_rides,
        coalesce(sum(coalesce(f.duration_seconds, 0)), 0) as bike_duration_seconds_sum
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
        coalesce(sum(f.gross_paid_usd), {{ dec_zero(18, 2) }}) as parking_revenue_usd,
        coalesce(sum(coalesce(f.paid_minutes, 0.0)), 0.0) as parking_paid_minutes_sum
    from {{ ref('fct_parking_transactions') }} f
    left join geo g
        on f.geo_id = g.geo_id
    group by 1, 2, 3
),
exp_keys as (
    select metric_date, neighborhood_name, tenant_id from bikes
    union distinct
    select metric_date, neighborhood_name, tenant_id from parking
),
expected as (
    select
        k.metric_date as metric_date,
        k.neighborhood_name as neighborhood_name,
        k.tenant_id as tenant_id,
        coalesce(w.weather_regime, '__NULL__') as exp_weather_regime,
        cast(coalesce(w.is_rainy_day, -1) as bigint) as exp_is_rainy_day,
        coalesce(w.precipitation_mm, -1.0) as exp_precipitation_mm,
        coalesce(b.bike_ride_count, 0) as bike_ride_count,
        coalesce(b.electric_bike_rides, 0) as electric_bike_rides,
        coalesce(b.member_bike_rides, 0) as member_bike_rides,
        coalesce(b.bike_duration_seconds_sum, 0) as bike_duration_seconds_sum,
        coalesce(p.parking_txn_count, 0) as parking_txn_count,
        coalesce(p.parking_revenue_usd, {{ dec_zero(18, 2) }}) as parking_revenue_usd,
        coalesce(p.parking_paid_minutes_sum, 0.0) as parking_paid_minutes_sum
    from exp_keys k
    left join bikes b
        on k.metric_date = b.metric_date and k.neighborhood_name = b.neighborhood_name and k.tenant_id = b.tenant_id
    left join parking p
        on k.metric_date = p.metric_date and k.neighborhood_name = p.neighborhood_name and k.tenant_id = p.tenant_id
    left join {{ ref('dim_weather_daily') }} w
        on k.metric_date = w.weather_date
),
mart as (
    select
        metric_date,
        neighborhood_name,
        tenant_id,
        count(*) as row_cnt,
        min(coalesce(weather_regime, '__NULL__')) as min_weather_regime,
        max(coalesce(weather_regime, '__NULL__')) as max_weather_regime,
        min(cast(coalesce(is_rainy_day, -1) as bigint)) as min_is_rainy_day,
        max(cast(coalesce(is_rainy_day, -1) as bigint)) as max_is_rainy_day,
        min(coalesce(precipitation_mm, -1.0)) as min_precipitation_mm,
        max(coalesce(precipitation_mm, -1.0)) as max_precipitation_mm,
        coalesce(sum(bike_ride_count), 0) as bike_ride_count,
        coalesce(sum(electric_bike_rides), 0) as electric_bike_rides,
        coalesce(sum(member_bike_rides), 0) as member_bike_rides,
        coalesce(sum(bike_duration_seconds_sum), 0) as bike_duration_seconds_sum,
        coalesce(sum(parking_txn_count), 0) as parking_txn_count,
        coalesce(sum(parking_revenue_usd), {{ dec_zero(18, 2) }}) as parking_revenue_usd,
        coalesce(sum(parking_paid_minutes_sum), 0.0) as parking_paid_minutes_sum
    from {{ ref('legacy_mart_transit_mobility_daily') }}
    group by 1, 2, 3
)
select
    'missing_or_mismatched_in_mart' as failure_kind,
    e.metric_date, e.neighborhood_name, e.tenant_id
from expected e
left join mart m
    on e.metric_date = m.metric_date and e.neighborhood_name = m.neighborhood_name and e.tenant_id = m.tenant_id
where m.metric_date is null
   or m.row_cnt != 1
   or m.min_weather_regime != e.exp_weather_regime
   or m.max_weather_regime != e.exp_weather_regime
   or m.min_is_rainy_day != e.exp_is_rainy_day
   or m.max_is_rainy_day != e.exp_is_rainy_day
   or abs(m.min_precipitation_mm - e.exp_precipitation_mm) > 1e-6
   or abs(m.max_precipitation_mm - e.exp_precipitation_mm) > 1e-6
   or m.bike_ride_count != e.bike_ride_count
   or m.electric_bike_rides != e.electric_bike_rides
   or m.member_bike_rides != e.member_bike_rides
   or m.bike_duration_seconds_sum != e.bike_duration_seconds_sum
   or m.parking_txn_count != e.parking_txn_count
   or m.parking_revenue_usd != e.parking_revenue_usd
   or abs(m.parking_paid_minutes_sum - e.parking_paid_minutes_sum) > 1e-6
union all
select
    'extra_key_in_mart' as failure_kind,
    m.metric_date, m.neighborhood_name, m.tenant_id
from mart m
left join expected e
    on m.metric_date = e.metric_date and m.neighborhood_name = e.neighborhood_name and m.tenant_id = e.tenant_id
where e.metric_date is null
