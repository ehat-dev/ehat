{{ config(materialized='incremental', unique_key='weather_date') }}

with agg as (
    select
        weather_date,
        max(temp_max_c) as temp_max_c,
        min(temp_min_c) as temp_min_c,
        max(precipitation_mm) as precipitation_mm,
        max(wind_speed_max_kmh) as wind_speed_max_kmh,
        avg(cloud_cover_mean_pct) as cloud_cover_mean_pct
    from {{ ref('stg_weather_daily') }}
    group by weather_date
)

select
    weather_date,
    temp_max_c,
    temp_min_c,
    precipitation_mm,
    wind_speed_max_kmh,
    cloud_cover_mean_pct,
    case when precipitation_mm is not null then {{ bool_flag('precipitation_mm >= 2.0') }} end as is_rainy_day,
    case
        when precipitation_mm is null then 'unknown'
        when precipitation_mm >= 10.0 then 'heavy_rain'
        when precipitation_mm >= 2.0 then 'light_rain'
        when cloud_cover_mean_pct >= 65.0 then 'foggy_overcast'
        when cloud_cover_mean_pct is null then 'unknown'
        else 'clear'
    end as weather_regime
from agg
