-- Rain determines the category without a cloud reading. Missing precipitation cannot establish a dry day.
select weather_date, precipitation_mm, cloud_cover_mean_pct, weather_regime
from {{ ref('dim_weather_daily') }}
where (precipitation_mm is null and (is_rainy_day is not null or weather_regime != 'unknown'))
   or (precipitation_mm is not null and is_rainy_day is null)
   or (cloud_cover_mean_pct is null and precipitation_mm < 2.0 and weather_regime != 'unknown')
   or (weather_regime = 'unknown' and precipitation_mm is not null
       and (cloud_cover_mean_pct is not null or precipitation_mm >= 2.0))
