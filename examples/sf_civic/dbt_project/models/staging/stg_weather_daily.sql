{{ config(materialized='view') }}

select
    {{ to_dt('weather_date') }} as weather_date,
    {{ to_dbl('temp_max_c') }} as temp_max_c,
    {{ to_dbl('temp_min_c') }} as temp_min_c,
    {{ to_dbl('precipitation_mm') }} as precipitation_mm,
    {{ to_dbl('wind_speed_max_kmh') }} as wind_speed_max_kmh,
    {{ to_dbl('cloud_cover_mean_pct') }} as cloud_cover_mean_pct
from {{ source('sf_civic_raw', 'raw_weather_daily') }}
where {{ to_dt('weather_date') }} is not null
  and (
      {{ to_dbl('temp_max_c') }} is not null
      or {{ to_dbl('temp_min_c') }} is not null
      or {{ to_dbl('precipitation_mm') }} is not null
      or {{ to_dbl('wind_speed_max_kmh') }} is not null
      or {{ to_dbl('cloud_cover_mean_pct') }} is not null
  )
